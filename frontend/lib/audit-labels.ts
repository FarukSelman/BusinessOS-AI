/**
 * Denetim günlüğünün TÜM Türkçe etiketleri tek yerde: işlem, varlık, kaynak,
 * rol ve alan adları. Backend'deki karşılıkları:
 *   işlem/kaynak  -> backend/app/modules/audit/models.py (ACTIONS, SOURCES)
 *   varlık        -> backend/app/modules/audit/policy.py (AUDITED[*].entity_type)
 * Bilinmeyen bir anahtar gelirse ham değer okunur biçimde gösterilir.
 */

export type AuditAction =
  | "create"
  | "update"
  | "delete"
  | "restore"
  | "approve"
  | "reject"
  | "login_success"
  | "login_failure"
  | "access_denied"
  | "purge";

export const ACTION_LABELS: Record<AuditAction, string> = {
  create: "Oluşturma",
  update: "Güncelleme",
  delete: "Silme",
  restore: "Geri alma",
  approve: "Onay",
  reject: "Ret",
  login_success: "Başarılı giriş",
  login_failure: "Başarısız giriş",
  access_denied: "Yetkisiz deneme",
  purge: "Süresi dolanların silinmesi",
};

/** Filtre listesinde gösterilen işlemler (purge işletme günlüğünde yer almaz). */
export const FILTER_ACTIONS: AuditAction[] = [
  "create",
  "update",
  "delete",
  "restore",
  "approve",
  "reject",
  "login_success",
  "login_failure",
  "access_denied",
];

export const SOURCE_LABELS: Record<string, string> = {
  api: "Panel",
  ai_agent: "Yapay zekâ",
  system: "Sistem",
  celery: "Zamanlanmış görev",
  public: "Online (müşteri)",
};

export const ROLE_LABELS: Record<string, string> = {
  OWNER: "Sahip",
  ADMIN: "Yönetici",
  EMPLOYEE: "Çalışan",
  VIEWER: "İzleyici",
};

export const ENTITY_LABELS: Record<string, string> = {
  business: "İşletme ayarları",
  membership: "Üyelik ve rol",
  invitation: "Davet",
  branch: "Şube",
  business_hours: "Çalışma saatleri",
  schedule_block: "Takvim bloğu",
  customer: "Müşteri",
  customer_tag: "Müşteri etiketi",
  customer_tag_assignment: "Etiket ataması",
  service: "Hizmet",
  staff: "Personel",
  staff_service: "Personelin hizmeti",
  staff_schedule: "Personel çizelgesi",
  appointment: "Randevu",
  invoice: "Fatura",
  expense: "Gelir-gider",
  expense_category: "Gider kategorisi",
  cash_register: "Kasa",
  cash_transaction: "Kasa hareketi",
  product: "Ürün",
  product_sale: "Ürün satışı",
  service_package: "Paket hizmet",
  customer_package: "Müşteri paketi",
  package_session: "Paket seansı",
  installment: "Taksit",
  loyalty_rule: "Parapuan kuralı",
  loyalty_transaction: "Parapuan hareketi",
  reminder_config: "Hatırlatma ayarı",
  survey: "Anket",
  customer_review: "Müşteri yorumu",
  document: "Belge",
  agent_action: "Yapay zekâ taslağı",
  user: "Kullanıcı hesabı",
  audit_log: "Denetim günlüğü",
};

/** Filtrede sunulan varlık türleri (alfabetik, Türkçe etikete göre). */
export const FILTER_ENTITIES = Object.keys(ENTITY_LABELS)
  .filter((k) => k !== "audit_log")
  .sort((a, b) => ENTITY_LABELS[a].localeCompare(ENTITY_LABELS[b], "tr"));

export const FIELD_LABELS: Record<string, string> = {
  name: "Ad",
  full_name: "Ad soyad",
  first_name: "Ad",
  last_name: "Soyad",
  title: "Başlık",
  description: "Açıklama",
  notes: "Notlar",
  phone: "Telefon",
  email: "E-posta",
  address: "Adres",
  website: "Web sitesi",
  logo_url: "Logo",
  slug: "Bağlantı adı",
  industry: "Sektör",
  plan: "Plan",
  status: "Durum",
  role: "Rol",
  color: "Renk",
  category: "Kategori",
  category_id: "Kategori",
  price: "Fiyat",
  amount: "Tutar",
  currency: "Para birimi",
  duration_minutes: "Süre (dk)",
  is_active: "Etkin",
  is_main: "Ana şube",
  is_closed: "Kapalı",
  is_working: "Çalışıyor",
  online_booking_auto_confirm: "Online randevuyu otomatik onayla",
  customer_name: "Müşteri adı",
  customer_phone: "Müşteri telefonu",
  customer_email: "Müşteri e-postası",
  customer_id: "Müşteri",
  service_id: "Hizmet",
  staff_id: "Personel",
  branch_id: "Şube",
  user_id: "Kullanıcı",
  business_id: "İşletme",
  appointment_id: "Randevu",
  appointment_date: "Randevu tarihi",
  start_time: "Başlangıç",
  end_time: "Bitiş",
  day_of_week: "Gün",
  open_time: "Açılış",
  close_time: "Kapanış",
  hours_before: "Kaç saat önce",
  channel: "Kanal",
  message_template: "Mesaj şablonu",
  reason: "Neden",
  rejection_reason: "Ret gerekçesi",
  action_type: "Taslak türü",
  requested_by: "İsteyen",
  approved_by: "Onaylayan",
  executed_at: "Uygulanma zamanı",
  invoice_number: "Fatura no",
  items: "Kalemler",
  subtotal: "Ara toplam",
  tax_rate: "KDV oranı",
  tax_amount: "KDV",
  total_amount: "Toplam",
  payment_method: "Ödeme yöntemi",
  paid_at: "Ödeme zamanı",
  due_date: "Vade",
  direction: "Yön",
  transaction_date: "İşlem tarihi",
  recurrence: "Tekrar",
  whatsapp_opt_in: "WhatsApp izni",
  whatsapp_opt_in_at: "WhatsApp izin zamanı",
  whatsapp_opt_in_source: "WhatsApp izin kaynağı",
  whatsapp_opt_out_at: "WhatsApp izin geri alma zamanı",
  rating: "Puan",
  comment: "Yorum",
  reply: "Yanıt",
  bio: "Biyografi",
  sale_price: "Satış fiyatı",
  purchase_price: "Alış fiyatı",
  current_stock: "Stok",
  expires_at: "Son geçerlilik",
  original_name: "Dosya adı",
};

export const DAY_LABELS = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"];

export const REDACTED_LABEL = "Değişti (içerik gizli)";
export const NON_MEMBER_LABEL = "Üye olmayan bir kullanıcı";

function humanize(key: string): string {
  const text = key.replace(/_/g, " ");
  return text.charAt(0).toLocaleUpperCase("tr") + text.slice(1);
}

export function actionLabel(action: string): string {
  return ACTION_LABELS[action as AuditAction] ?? humanize(action);
}

export function entityLabel(entity: string | null | undefined): string {
  if (!entity) return "—";
  return ENTITY_LABELS[entity] ?? humanize(entity);
}

export function sourceLabel(source: string): string {
  return SOURCE_LABELS[source] ?? humanize(source);
}

export function roleLabel(role: string | null | undefined): string {
  if (!role) return "—";
  return ROLE_LABELS[role] ?? humanize(role);
}

export function fieldLabel(field: string): string {
  return FIELD_LABELS[field] ?? humanize(field);
}

const TIME_FORMAT = new Intl.DateTimeFormat("tr-TR", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Europe/Istanbul",
});

/** "21 Ara 2026 18:40" (Europe/Istanbul, işletmenin saati). */
export function formatAuditTime(iso: string): string {
  return TIME_FORMAT.format(new Date(iso)).replace(",", "");
}

export const LOGIN_METHOD_LABELS: Record<string, string> = {
  password: "Parola",
  google: "Google",
};

export const LOGIN_REASON_LABELS: Record<string, string> = {
  bad_password: "Yanlış parola",
  unknown_user: "Kayıtlı olmayan e-posta",
  inactive: "Hesap aktif değil",
  email_not_verified: "E-posta doğrulanmamış",
};

export const HTTP_METHOD_LABELS: Record<string, string> = {
  GET: "Görüntüleme",
  POST: "Ekleme",
  PUT: "Değiştirme",
  PATCH: "Değiştirme",
  DELETE: "Silme",
};
