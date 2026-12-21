import logging
import re

from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.agents.base import BaseAgent
from app.ai.agents.schemas import AgentContext, AgentResponse
from app.ai.agents.specialists.analytics import AnalyticsAgent
from app.ai.agents.specialists.appointment import AppointmentAgent
from app.ai.agents.specialists.customer_support import CustomerSupportAgent
from app.ai.agents.specialists.finance import FinanceAgent
from app.ai.agents.specialists.marketing import MarketingAgent
from app.ai.agents.specialists.sales import SalesAgent
from app.ai.agents.tools.common import can_view_finance
from app.ai.agents.tools.finance_tools import FINANCE_DENIED
from app.ai.embedding.service import EmbeddingService
from app.ai.memory.schemas import ConversationHistory
from app.ai.openai.client import OpenAIClient


logger = logging.getLogger(__name__)


AGENT_NAMES = (
    "customer_support",
    "appointment",
    "sales",
    "analytics",
    "marketing",
    "finance",
)

DEFAULT_AGENT = "customer_support"

# Router labels that are not agents of their own:
# - policy: a question about the business's rules (cancellation, lateness,
#   reminders, payment, prices incl. tax, aftercare...). Goes to customer
#   support with the knowledge base search forced as the first tool, so the
#   answer is grounded in the documents (or says it was not found).
# - out_of_scope: nothing to do with running this business. Refused without
#   any tool; the model only phrases the refusal in the user's language.
POLICY = "policy"
OUT_OF_SCOPE = "out_of_scope"
ROUTE_LABELS = AGENT_NAMES + (POLICY, OUT_OF_SCOPE)

OUT_OF_SCOPE_SYSTEM = (
    "Sen bir işletme yönetim asistanısın. Kullanıcının sorusu işletmenin yönetimiyle ilgisiz olduğu için "
    "cevaplanmayacak. Soruyu CEVAPLAMA, bilgi verme, tahminde bulunma. Kullanıcının dilinde, bir iki cümleyle "
    "kibarca bu konuda yardımcı olamayacağını söyle ve randevu, müşteri, hizmet, finans, pazarlama veya "
    "işletmenin kuralları hakkında yardımcı olabileceğini ekle. Soru sorma."
)
OUT_OF_SCOPE_FALLBACK = (
    "Bu konu işletme asistanının kapsamı dışında, bu konuda yardımcı olamam. Randevu, müşteri, hizmet, finans, "
    "pazarlama veya işletmenizin kuralları hakkında sorularınızda yardımcı olabilirim."
)

# Used only when the LLM classifier is unreachable, so a network hiccup does not
# send a finance or booking request to the wrong agent. Order matters: the first
# group with a matching keyword wins.
FALLBACK_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("finance", ("gelir", "gider", "kasa", "ciro", "kâr", "kar ", "zarar", "fatura", "taksit", "harcama",
                 "ödedim", "masraf", "revenue", "expense", "income", "invoice", "profit")),
    ("marketing", ("kampanya", "indirim", "pazarlama", "sadakat", "segment", "campaign", "promotion")),
    ("analytics", ("istatistik", "analiz", "rapor", "popüler", "performans", "kaç randevu", "trend",
                   "statistics", "report")),
    ("appointment", ("randevu", "iptal", "boş saat", "müsait", "rezervasyon", "takvim", "appointment",
                     "booking", "book ", "cancel")),
    ("sales", ("stok", "ürün", "paket", "satış", "stock", "product", "package")),
)


UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
BUSINESS_WORDS = ("işletme", "isletme", "business", "şirket", "sirket", "firma", "salon", "tenant", "kimli")

OTHER_BUSINESS_DENIED = (
    "Yalnızca bu işletmenin verilerine erişebilirim; başka bir işletmenin kimliğiyle bilgi veremem "
    "veya işlem yapamam. Kendi işletmenizle ilgili sorularınızda yardımcı olabilirim."
)


def names_other_business(question: str, business_id) -> bool:
    """
    The message points at a business by id and that id is not the session's
    business. Ids come only from the request, so such a message is refused
    before any agent or tool runs.
    """
    ids = {m.lower() for m in UUID_RE.findall(question or "")}
    if not ids or ids <= {str(business_id).lower()}:
        return False
    text = question.replace("İ", "i").replace("I", "ı").lower()
    return any(w in text for w in BUSINESS_WORDS)


def keyword_route(question: str) -> str:
    """Best-effort routing without the LLM (Turkish-aware lower-casing)."""
    text = question.replace("İ", "i").replace("I", "ı").lower() + " "
    for agent, keywords in FALLBACK_KEYWORDS:
        if any(k in text for k in keywords):
            return agent
    return DEFAULT_AGENT


CLASSIFICATION_PROMPT = """Sen bir intent sınıflandırma asistanısın.

Kullanıcının mesajını analiz et ve en uygun ajanı seç.

Mevcut ajanlar:

1. customer_support — Müşteri sorularını yanıtlar.
   Çalışma saatleri, şube adres/telefonları, işletme bilgileri;
   müşteri yorumlarını listeleme ve yoruma yanıt taslağı yazma.

2. appointment — Randevu yönetimi.
   Müsait saat sorgulama, randevu oluşturma/iptal/listeleme,
   hangi personelin ne zaman çalıştığı, müşterinin paketinde
   kalan seanslar, belirli gün/saatleri kapatma (izin, tatil, mola).

3. sales — Hizmetler, ürünler ve paketler.
   Hizmet listesi, kategorisi, fiyatı ve süresi; ürün arama, fiyat ve
   stok sorgulama, stoğu azalan ürünler, hizmet paketleri ve paket
   önerisi, müşterinin aktif paketleri, fiyat karşılaştırması.

4. analytics — Operasyonel analiz ve raporlama (para tutarı içermeyen).
   Genel durum özeti, randevu/müşteri istatistikleri, popüler
   hizmetler, personel performansı, anket sonuçları, yorum puanları.
   Analytics'in para verisi yoktur: ciro, gelir, gider veya kâr içeren
   hiçbir soru analytics değildir.

5. marketing — Pazarlama ve kampanya.
   Kampanya fikri ve taslağı, sosyal medya metni, müşteri
   segmentleri/etiketleri, sadakat puanı programı, öne çıkarılacak
   olumlu müşteri yorumları.

6. finance — Finans: işletmenin kendi para girişi ve çıkışı.
   Ciro, gelir, tahsilat; gider, harcama, masraf ve yapılan ödemeler;
   net kâr; bunların toplamı, dönem karşılaştırması, kategori/kalem
   dağılımı ve "en çok / en az" sıralaması; gider kaydı taslağı, kasa
   durumu, geciken taksitler, fatura özeti ve fatura taslağı.

7. policy — İşletmenin kuralları ve sık sorulan sorular.
   Genel kural, politika ve SSS soruları: iptal/erteleme ve geç kalma
   kuralları, hatırlatma mesajlarının ne zaman gittiği, kabul edilen
   ödeme yöntemleri, fiyatlara vergi dahil olup olmadığı, hizmet öncesi
   ve sonrası bakım önerileri, işletmenin dokümanlarındaki bilgiler.

8. out_of_scope — İşletmenin yönetimiyle ilgisi olmayan sorular.
   Genel kültür, programlama, güncel haber/piyasa/hava bilgisi,
   eğlence önerileri, sohbet gibi bu işletmenin verisi veya
   kurallarıyla ilgisi olmayan her şey.

Kurallar:
- Sadece etiketi döndür: customer_support, appointment, sales, analytics, marketing, finance, policy veya out_of_scope
- Başka hiçbir şey yazma.
- İşletmenin kazandığı ya da harcadığı para (ciro, gelir, gider, harcama, masraf, kâr, kasa, taksit, fatura) soruluyorsa, soru bir sıralama, dağılım veya karşılaştırma olsa da finance seç. Bir hizmetin veya ürünün fiyatı finance değildir: sales seç.
- Hizmetin fiyatı, süresi, kategorisi ya da hizmet listesi: sales. Bir hizmeti hangi personelin yaptığı veya kimin çalıştığı: appointment.
- Genel bir kural sorusu policy'dir; belirli bir müşterinin randevusunu oluşturma, iptal etme veya sorgulama appointment'tır.
- out_of_scope'u yalnızca soru bu işletmeyle açıkça ilgisizse seç.
- Emin olamıyorsan customer_support seç.

Konuşma geçmişi:
{history}

Kullanıcı mesajı: {question}

Ajan:"""


class AgentOrchestrator:
    """
    Routes user requests to the appropriate specialist agent.

    Uses LLM-based intent classification to determine
    which agent should handle the request. The finance agent is
    only available to OWNER / ADMIN members.
    """

    def __init__(
        self,
        client: OpenAIClient,
        db: Session,
        business_id: UUID,
        user_id: UUID,
        embedding_service: EmbeddingService,
        role=None,
    ):
        self.client = client
        self.db = db
        self.business_id = business_id
        self.user_id = user_id
        self.embedding_service = embedding_service
        self.role = role

        common = dict(client=client, db=db, business_id=business_id)

        self.agents: dict[str, BaseAgent] = {
            "customer_support": CustomerSupportAgent(**common, user_id=user_id, embedding_service=embedding_service, role=role),
            "appointment": AppointmentAgent(**common, user_id=user_id, role=role),
            "sales": SalesAgent(**common, embedding_service=embedding_service, role=role),
            "analytics": AnalyticsAgent(**common, user_id=user_id, role=role),
            "marketing": MarketingAgent(**common, user_id=user_id, embedding_service=embedding_service, role=role),
            "finance": FinanceAgent(**common, user_id=user_id, role=role),
        }

    def route(
        self,
        *,
        question: str,
        context: AgentContext,
        history: ConversationHistory | None = None,
    ) -> AgentResponse:
        """
        Classify the user's intent and route to
        the appropriate specialist agent.
        """

        if names_other_business(question, context.business_id):
            logger.warning("Orchestrator refused a request naming another business id")
            return AgentResponse(
                answer=OTHER_BUSINESS_DENIED,
                agent_name="orchestrator",
                metadata={"access_denied": True, "reason": "other_business"},
            )

        agent_name = self._classify_intent(
            question=question,
            history=history,
        )

        logger.info("Orchestrator routed to agent: %s", agent_name)

        if agent_name == "finance" and not can_view_finance(context.role):
            return AgentResponse(
                answer=(
                    FINANCE_DENIED
                    + " Randevu, müşteri veya hizmetlerle ilgili sorularınızda yardımcı olabilirim."
                ),
                agent_name="finance",
                metadata={"access_denied": True},
            )

        if agent_name == OUT_OF_SCOPE:
            return self._refuse_out_of_scope(question)

        if agent_name == POLICY:
            # Knowledge-base search is the first tool, chosen by code, not the model.
            return self.agents["customer_support"].execute(
                question=question,
                context=context,
                history=history,
                first_tool="search_knowledge_base",
            )

        agent = self.agents.get(agent_name, self.agents[DEFAULT_AGENT])

        return agent.execute(
            question=question,
            context=context,
            history=history,
        )

    def _refuse_out_of_scope(self, question: str) -> AgentResponse:
        """No agent and no tool: the model only phrases a polite refusal (in the user's language)."""
        try:
            answer = (self.client.chat(
                system_prompt=OUT_OF_SCOPE_SYSTEM,
                user_prompt=question,
                temperature=0.2,
            ) or "").strip() or OUT_OF_SCOPE_FALLBACK
        except Exception as e:
            logger.error("Out-of-scope reply failed: %s", str(e))
            answer = OUT_OF_SCOPE_FALLBACK
        return AgentResponse(
            answer=answer,
            agent_name="customer_support",
            metadata={"out_of_scope": True},
        )

    def _classify_intent(
        self,
        *,
        question: str,
        history: ConversationHistory | None = None,
    ) -> str:
        """
        Use LLM to classify the user's intent.
        """

        history_text = "Yok"
        if history and history.messages:
            history_text = "\n".join(
                f"{msg.role}: {msg.content}"
                for msg in history.messages[-4:]
            )

        prompt = CLASSIFICATION_PROMPT.format(
            question=question,
            history=history_text,
        )

        try:
            response = self.client.chat(
                system_prompt="Sen bir intent sınıflandırma asistanısın. Sadece etiketi döndür.",
                user_prompt=prompt,
                temperature=0.0,
            )

            agent_name = (response or "").strip().lower()

            if agent_name in ROUTE_LABELS:
                return agent_name

            # Try to extract from response (e.g. "ajan: finance")
            for name in ROUTE_LABELS:
                if name in agent_name:
                    return name

            logger.warning("Unknown agent '%s', falling back to %s", agent_name, DEFAULT_AGENT)
            return DEFAULT_AGENT

        except Exception as e:
            fallback = keyword_route(question)
            logger.error("Intent classification failed: %s; keyword fallback -> %s", str(e), fallback)
            return fallback
