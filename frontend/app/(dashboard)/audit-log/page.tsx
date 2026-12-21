"use client";

import { Suspense, useEffect, useState, type ReactNode } from "react";
import {
  Ban,
  Bot,
  CheckCircle2,
  EyeOff,
  LogIn,
  Pencil,
  Plus,
  RotateCcw,
  ScrollText,
  ShieldAlert,
  Trash2,
  X,
  XCircle,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Pagination } from "@/components/ui/pagination";
import { Select } from "@/components/ui/select";
import { ManageOnly } from "@/components/layout/finance-only";
import {
  listAuditLogsPage,
  listMemberships,
  LIST_PAGE_SIZE,
  type AuditFieldChange,
  type AuditLogEntry,
} from "@/lib/api";
import {
  actionLabel,
  DAY_LABELS,
  entityLabel,
  fieldLabel,
  FILTER_ACTIONS,
  FILTER_ENTITIES,
  formatAuditTime,
  HTTP_METHOD_LABELS,
  LOGIN_METHOD_LABELS,
  LOGIN_REASON_LABELS,
  NON_MEMBER_LABEL,
  REDACTED_LABEL,
  roleLabel,
  sourceLabel,
} from "@/lib/audit-labels";
import { getActiveBusinessId } from "@/lib/business";
import { useListQuery } from "@/lib/use-list-query";
import { cn } from "@/lib/utils";
import type { Membership } from "@/types/membership";

// useSearchParams (sayfa ve filtreler URL'de) bir Suspense sınırı ister.
export default function AuditLogPage() {
  return (
    <Suspense fallback={<p className="text-sm text-ink-muted">Yükleniyor...</p>}>
      <ManageOnly>
        <AuditLogContent />
      </ManageOnly>
    </Suspense>
  );
}

const FILTERS = ["date_from", "date_to", "actor_user_id", "action", "entity_type"] as const;

// İşlem rozetleri: anlam her zaman ikon + metinle verilir, renk yalnızca destekler (WCAG 1.4.1).
const ACTION_STYLE: Record<string, { icon: typeof Plus; className: string }> = {
  create: { icon: Plus, className: "border-success-border bg-success-soft text-success" },
  update: { icon: Pencil, className: "border-info-border bg-info-soft text-info" },
  delete: { icon: Trash2, className: "border-danger-border bg-danger-soft text-danger" },
  restore: { icon: RotateCcw, className: "border-violet-border bg-violet-soft text-violet" },
  approve: { icon: CheckCircle2, className: "border-success-border bg-success-soft text-success" },
  reject: { icon: XCircle, className: "border-warning-border bg-warning-soft text-warning" },
  login_success: { icon: LogIn, className: "border-neutral-border bg-neutral-soft text-neutral" },
  login_failure: { icon: ShieldAlert, className: "border-warning-border bg-warning-soft text-warning" },
  access_denied: { icon: Ban, className: "border-danger-border bg-danger-soft text-danger" },
};

function ActionBadge({ action }: { action: string }) {
  const style = ACTION_STYLE[action] ?? { icon: ScrollText, className: "border-border bg-surface text-ink" };
  const Icon = style.icon;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-medium",
        style.className
      )}
    >
      <Icon className="h-3.5 w-3.5" aria-hidden="true" />
      {actionLabel(action)}
    </span>
  );
}

function SourceText({ source }: { source: string }) {
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap">
      {source === "ai_agent" && <Bot className="h-3.5 w-3.5 text-accent-text" aria-hidden="true" />}
      {sourceLabel(source)}
    </span>
  );
}

function isNonMember(entry: AuditLogEntry) {
  return entry.meta?.non_member === true;
}

/** Kişi adı; yoksa kim olduğunu anlatan bir ifade (üye olmayan, müşteri, sistem). */
function actorText(entry: AuditLogEntry): string {
  if (entry.actor_name) return entry.actor_name;
  if (isNonMember(entry)) return NON_MEMBER_LABEL;
  if (entry.source === "public") return "Müşteri (online)";
  if (entry.source === "celery" || entry.source === "system") return "Sistem";
  if (entry.actor_user_id) return "Silinmiş kullanıcı";
  return "—";
}

function str(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

/** Varlık sütunu: türü; yetkisiz denemede hangi sayfaya girilmek istendiği. */
function entityText(entry: AuditLogEntry): string {
  if (entry.action === "access_denied") {
    const route = str(entry.meta?.route);
    return route ? route.replace(/^\/api\/v1\/businesses\/\{id\}/, "") || "/" : "—";
  }
  return entityLabel(entry.entity_type);
}

/** Yapay zekâ taslağıyla ilgili satırlar için tek cümlelik açıklama. */
function aiSummary(entry: AuditLogEntry): string | null {
  if (entry.source !== "ai_agent") return null;
  const who = actorText(entry);
  if (entry.entity_type === "agent_action" && entry.action === "create") {
    return `Yapay zekâ asistanı bir taslak hazırladı (isteyen: ${who}). Onay bekliyor.`;
  }
  if (!entry.meta?.agent_action_id) return null;
  if (entry.action === "reject") return `Yapay zekâ taslağı, ${who} tarafından reddedildi.`;
  return `Yapay zekâ taslağından, ${who} tarafından onaylandı.`;
}

function AuditLogContent() {
  const businessId = getActiveBusinessId();
  const [selected, setSelected] = useState<AuditLogEntry | null>(null);
  const [members, setMembers] = useState<Membership[]>([]);

  const list = useListQuery<AuditLogEntry>(
    FILTERS,
    ({ page, filters, signal }) =>
      listAuditLogsPage(businessId!, {
        page,
        size: LIST_PAGE_SIZE,
        date_from: filters.date_from || undefined,
        date_to: filters.date_to || undefined,
        actor_user_id: filters.actor_user_id || undefined,
        action: filters.action || undefined,
        entity_type: filters.entity_type || undefined,
        signal,
      }),
    !!businessId
  );
  const filtersActive = FILTERS.some((k) => list.filters[k]);

  useEffect(() => {
    if (!businessId) return;
    listMemberships(businessId)
      .then(setMembers)
      .catch(() => setMembers([]));
  }, [businessId]);

  const clearFilters = () => {
    for (const k of FILTERS) list.setFilter(k, "");
  };

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-ink">Denetim günlüğü</h1>
        <p className="text-sm text-ink-muted">
          İşletmede kimin, ne zaman, neyi değiştirdiği. Kayıtlar değiştirilemez; kişisel veriler maskelenir.
        </p>
      </div>

      <Card>
        <CardContent className="p-4">
          <form
            className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5"
            aria-label="Denetim günlüğü filtreleri"
            onSubmit={(e) => e.preventDefault()}
          >
            <div className="space-y-1.5">
              <Label htmlFor="audit-from">Başlangıç tarihi</Label>
              <Input
                id="audit-from"
                type="date"
                value={list.filters.date_from}
                max={list.filters.date_to || undefined}
                onChange={(e) => list.setFilter("date_from", e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="audit-to">Bitiş tarihi</Label>
              <Input
                id="audit-to"
                type="date"
                value={list.filters.date_to}
                min={list.filters.date_from || undefined}
                onChange={(e) => list.setFilter("date_to", e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="audit-user">Kullanıcı</Label>
              <Select
                id="audit-user"
                value={list.filters.actor_user_id}
                onChange={(e) => list.setFilter("actor_user_id", e.target.value)}
              >
                <option value="">Tümü</option>
                {members.map((m) => (
                  <option key={m.user.id} value={m.user.id}>
                    {`${m.user.first_name} ${m.user.last_name}`.trim()} ({roleLabel(m.role)})
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="audit-action">İşlem türü</Label>
              <Select
                id="audit-action"
                value={list.filters.action}
                onChange={(e) => list.setFilter("action", e.target.value)}
              >
                <option value="">Tümü</option>
                {FILTER_ACTIONS.map((a) => (
                  <option key={a} value={a}>
                    {actionLabel(a)}
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="audit-entity">Varlık türü</Label>
              <Select
                id="audit-entity"
                value={list.filters.entity_type}
                onChange={(e) => list.setFilter("entity_type", e.target.value)}
              >
                <option value="">Tümü</option>
                {FILTER_ENTITIES.map((k) => (
                  <option key={k} value={k}>
                    {entityLabel(k)}
                  </option>
                ))}
              </Select>
            </div>
          </form>
          {filtersActive && (
            <Button variant="ghost" size="sm" className="mt-3" onClick={clearFilters}>
              <X className="h-4 w-4" aria-hidden="true" />
              Filtreleri temizle
            </Button>
          )}
        </CardContent>
      </Card>

      {!businessId && (
        <p role="alert" className="text-sm text-danger">
          Aktif işletme bulunamadı.
        </p>
      )}
      {list.error && (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-md border border-danger-border bg-danger-soft p-3 text-sm text-danger">
          <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span className="flex-1">Denetim günlüğü yüklenemedi: {list.error}</span>
          <Button variant="outline" size="sm" onClick={list.reload}>
            Tekrar dene
          </Button>
        </div>
      )}

      {list.initialLoading ? (
        <p className="text-sm text-ink-muted" aria-live="polite">
          Yükleniyor...
        </p>
      ) : list.items.length === 0 && !list.error ? (
        <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-border bg-surface-elevated px-6 py-12 text-center">
          <ScrollText className="h-6 w-6 text-ink-muted" aria-hidden="true" />
          <p className="font-medium text-ink">{filtersActive ? "Bu filtrelere uyan kayıt yok." : "Henüz kayıt yok."}</p>
          {filtersActive && (
            <Button variant="outline" size="sm" onClick={clearFilters}>
              Filtreleri temizle
            </Button>
          )}
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          <div
            className={cn(
              "overflow-x-auto rounded-lg border border-border bg-surface-elevated transition-opacity",
              list.loading && "opacity-60"
            )}
            aria-busy={list.loading}
          >
            <table className="w-full min-w-[760px] text-left text-sm">
              <caption className="sr-only">
                Denetim günlüğü kayıtları, en yeni en üstte. Ayrıntı için satırdaki zamana basın.
              </caption>
              <thead className="border-b border-border bg-surface text-xs font-semibold uppercase tracking-wide text-ink-muted">
                <tr>
                  <th scope="col" className="px-4 py-3">Zaman</th>
                  <th scope="col" className="px-4 py-3">Kullanıcı</th>
                  <th scope="col" className="px-4 py-3">Rol</th>
                  <th scope="col" className="px-4 py-3">Kaynak</th>
                  <th scope="col" className="px-4 py-3">İşlem</th>
                  <th scope="col" className="px-4 py-3">Varlık</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {list.items.map((entry) => (
                  <tr
                    key={entry.id}
                    className="cursor-pointer text-ink hover:bg-surface"
                    onClick={() => setSelected(entry)}
                  >
                    <td className="px-4 py-3 whitespace-nowrap">
                      <button
                        type="button"
                        className="rounded font-medium text-accent-text underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                        onClick={(e) => {
                          e.stopPropagation();
                          setSelected(entry);
                        }}
                        aria-label={`${formatAuditTime(entry.occurred_at)}, ${actionLabel(entry.action)}: ayrıntıyı aç`}
                      >
                        <time dateTime={entry.occurred_at}>{formatAuditTime(entry.occurred_at)}</time>
                      </button>
                    </td>
                    <td className={cn("px-4 py-3", !entry.actor_name && "italic text-ink-muted")}>{actorText(entry)}</td>
                    <td className="px-4 py-3 text-ink-muted">{roleLabel(entry.actor_role)}</td>
                    <td className="px-4 py-3 text-ink-muted">
                      <SourceText source={entry.source} />
                    </td>
                    <td className="px-4 py-3">
                      <ActionBadge action={entry.action} />
                    </td>
                    <td className="px-4 py-3">{entityText(entry)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={list.page}
            pageCount={list.pageCount}
            total={list.total}
            loading={list.loading}
            onPageChange={list.setPage}
          />
        </div>
      )}

      <Dialog open={selected !== null} onOpenChange={(open) => !open && setSelected(null)}>
        {selected && (
          <DialogContent
            className="left-auto right-0 top-0 h-dvh max-w-lg translate-x-0 translate-y-0 overflow-y-auto rounded-none rounded-l-lg p-0"
            aria-describedby="audit-detail-summary"
          >
            <AuditDetail entry={selected} onClose={() => setSelected(null)} />
          </DialogContent>
        )}
      </Dialog>
    </div>
  );
}

// ---------------------------------------------------------------- detay paneli

function formatValue(field: string, value: unknown): ReactNode {
  if (value === undefined) return <span className="text-ink-muted">—</span>;
  if (value === null || value === "") return <span className="italic text-ink-muted">boş</span>;
  if (typeof value === "boolean") return value ? "Evet" : "Hayır";
  if (field === "role" && typeof value === "string") return roleLabel(value);
  if (field === "day_of_week" && typeof value === "number") return DAY_LABELS[value] ?? String(value);
  if (typeof value === "object") {
    return (
      <code className="block max-h-40 overflow-auto whitespace-pre-wrap break-all rounded bg-surface px-2 py-1 text-xs">
        {JSON.stringify(value, null, 2)}
      </code>
    );
  }
  return <span className="break-words">{String(value)}</span>;
}

function ChangeRows({ changes }: { changes: Record<string, AuditFieldChange> }) {
  return (
    <table className="w-full text-left text-sm">
      <caption className="sr-only">Alan bazında önce ve sonra değerleri</caption>
      <thead className="text-xs font-semibold uppercase tracking-wide text-ink-muted">
        <tr>
          <th scope="col" className="w-1/3 py-2 pr-3">Alan</th>
          <th scope="col" className="py-2 pr-3">Önce</th>
          <th scope="col" className="py-2">Sonra</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-border align-top">
        {Object.entries(changes).map(([field, change]) => (
          <tr key={field}>
            <th scope="row" className="py-2 pr-3 font-medium text-ink">
              {fieldLabel(field)}
            </th>
            {change.changed ? (
              <td colSpan={2} className="py-2 text-ink-muted">
                <span className="inline-flex items-center gap-1.5">
                  <EyeOff className="h-3.5 w-3.5" aria-hidden="true" />
                  {REDACTED_LABEL}
                </span>
              </td>
            ) : (
              <>
                <td className="py-2 pr-3 text-ink-muted">
                  {"old" in change ? (
                    <>
                      <span className="sr-only">Önce: </span>
                      {formatValue(field, change.old)}
                    </>
                  ) : (
                    <span className="text-ink-muted">—</span>
                  )}
                </td>
                <td className="py-2 font-medium text-ink">
                  {"new" in change ? (
                    <>
                      <span className="sr-only">Sonra: </span>
                      {formatValue(field, change.new)}
                    </>
                  ) : (
                    <span className="font-normal text-ink-muted">—</span>
                  )}
                </td>
              </>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-3 gap-3 py-1.5 text-sm">
      <dt className="text-ink-muted">{label}</dt>
      <dd className="col-span-2 break-words text-ink">{children}</dd>
    </div>
  );
}

function AuditDetail({ entry, onClose }: { entry: AuditLogEntry; onClose: () => void }) {
  const ai = aiSummary(entry);
  const meta = entry.meta ?? {};
  const isLogin = entry.action === "login_success" || entry.action === "login_failure";
  const changes = entry.changes && Object.keys(entry.changes).length > 0 ? entry.changes : null;

  return (
    <div className="flex min-h-full flex-col">
      <div className="flex items-start justify-between gap-3 border-b border-border p-5">
        <div className="space-y-1">
          <DialogTitle className="flex flex-wrap items-center gap-2">
            <ActionBadge action={entry.action} />
            <span>{entityText(entry)}</span>
          </DialogTitle>
          <DialogDescription id="audit-detail-summary" className="mt-0">
            <time dateTime={entry.occurred_at}>{formatAuditTime(entry.occurred_at)}</time> · {actorText(entry)}
          </DialogDescription>
        </div>
        <Button variant="ghost" size="icon" onClick={onClose} aria-label="Ayrıntıyı kapat">
          <X className="h-5 w-5" aria-hidden="true" />
        </Button>
      </div>

      <div className="flex flex-col gap-5 p-5">
        {ai && (
          <p
            role="note"
            className="flex items-start gap-2 rounded-md border border-border bg-surface px-3 py-2 text-sm text-ink"
          >
            <Bot className="mt-0.5 h-4 w-4 shrink-0 text-accent-text" aria-hidden="true" />
            {ai}
          </p>
        )}
        {isNonMember(entry) && (
          <p role="note" className="flex items-start gap-2 rounded-md border border-border bg-surface px-3 py-2 text-sm text-ink">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden="true" />
            Bu işletmenin üyesi olmayan bir kullanıcı erişmeye çalıştı. Kişisel verilerin korunması için kimliği
            gösterilmez.
          </p>
        )}

        <dl className="divide-y divide-border">
          <Row label="Kullanıcı">{actorText(entry)}</Row>
          <Row label="Rol">{roleLabel(entry.actor_role)}</Row>
          <Row label="Kaynak">
            <SourceText source={entry.source} />
          </Row>
          {entry.action === "access_denied" && (
            <>
              <Row label="Denenen">
                {HTTP_METHOD_LABELS[str(meta.method) ?? ""] ?? str(meta.method) ?? "—"} · {entityText(entry)}
              </Row>
              {str(meta.message) && <Row label="Yanıt">{str(meta.message)}</Row>}
            </>
          )}
          {isLogin && (
            <>
              <Row label="Yöntem">{LOGIN_METHOD_LABELS[str(meta.method) ?? ""] ?? str(meta.method) ?? "—"}</Row>
              {str(meta.reason) && (
                <Row label="Neden">{LOGIN_REASON_LABELS[str(meta.reason)!] ?? str(meta.reason)}</Row>
              )}
            </>
          )}
        </dl>

        <section aria-labelledby="audit-changes-title" className="space-y-2">
          <h2 id="audit-changes-title" className="font-display text-sm font-semibold text-ink">
            Değişiklikler
          </h2>
          {changes ? (
            <ChangeRows changes={changes} />
          ) : (
            <p className="text-sm text-ink-muted">Bu kayıtta alan değişikliği yok.</p>
          )}
          <p className="text-xs text-ink-muted">
            Telefon ve e-posta maskeli saklanır; serbest metinlerin içeriği kaydedilmez.
          </p>
        </section>

        <section aria-labelledby="audit-tech-title" className="space-y-1">
          <h2 id="audit-tech-title" className="font-display text-sm font-semibold text-ink">
            Teknik bilgi
          </h2>
          <dl className="divide-y divide-border">
            {entry.entity_id && (
              <Row label="Kayıt kimliği">
                <code className="text-xs">{entry.entity_id}</code>
              </Row>
            )}
            <Row label="İstek kimliği">
              <code className="text-xs">{entry.request_id ?? "—"}</code>
            </Row>
            <Row label="IP (kısaltılmış)">{entry.ip_prefix ?? "—"}</Row>
            <Row label="Tarayıcı">{entry.client ?? "—"}</Row>
          </dl>
        </section>
      </div>
    </div>
  );
}
