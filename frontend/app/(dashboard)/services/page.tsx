"use client";

import { Suspense, useState } from "react";
import Link from "next/link";
import { Plus, Pencil, Trash2, Search, ListChecks, Clock, Power } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Pagination } from "@/components/ui/pagination";
import { Can, PermissionNote } from "@/components/auth/can";
import { useConfirm } from "@/components/providers/confirm-dialog-provider";
import { ApiError, createService, deleteService, listServicesPage, updateService } from "@/lib/api";
import { getActiveBusinessId } from "@/lib/business";
import { useListQuery } from "@/lib/use-list-query";
import { cn, formatCurrency } from "@/lib/utils";
import type { BusinessService, ServiceStatus } from "@/types/service";

// useSearchParams (sayfa/arama/durum URL'de) bir Suspense sınırı ister.
export default function ServicesPage() {
  return (
    <Suspense fallback={<p className="text-sm text-ink-muted">Yükleniyor...</p>}>
      <ServicesPageContent />
    </Suspense>
  );
}

const SERVICE_FILTERS = ["status"] as const;

interface FormState {
  name: string;
  category: string;
  duration_minutes: string;
  price: string;
  description: string;
  status: ServiceStatus;
}

const EMPTY_FORM: FormState = { name: "", category: "", duration_minutes: "", price: "", description: "", status: "ACTIVE" };

function toForm(s: BusinessService): FormState {
  return {
    name: s.name,
    category: s.category ?? "",
    duration_minutes: s.duration_minutes ? String(s.duration_minutes) : "",
    price: String(Number(s.price)),
    description: s.description ?? "",
    status: s.status,
  };
}

function toPayload(f: FormState) {
  return {
    name: f.name.trim(),
    category: f.category.trim() || null,
    duration_minutes: f.duration_minutes ? Number(f.duration_minutes) : null,
    price: f.price === "" ? 0 : Number(f.price),
    description: f.description.trim() || null,
    status: f.status,
  };
}

/** Backend'in Türkçe hata metni (403 dahil); yoksa işleme özel genel metin. */
function messageOf(err: unknown, fallback: string) {
  return err instanceof ApiError && err.message ? err.message : fallback;
}

function ServicesPageContent() {
  const businessId = getActiveBusinessId();
  const confirmDialog = useConfirm();

  // Sayfa, arama (ad, kategori) ve durum backend'de; durum URL'de.
  const list = useListQuery<BusinessService>(
    SERVICE_FILTERS,
    ({ page, search, filters, signal }) => listServicesPage(businessId!, { page, search, status: filters.status, signal }),
    !!businessId
  );

  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);

  function openCreate() {
    setEditingId(null);
    setForm(EMPTY_FORM);
    setShowForm(true);
  }

  function openEdit(s: BusinessService) {
    setEditingId(s.id);
    setForm(toForm(s));
    setShowForm(true);
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!businessId) return;
    setSaving(true);
    try {
      if (editingId) {
        await updateService(businessId, editingId, toPayload(form));
        toast.success("Hizmet güncellendi.");
      } else {
        await createService(businessId, toPayload(form));
        toast.success("Hizmet eklendi.");
      }
      setShowForm(false);
      list.reload();
    } catch (err) {
      toast.error(messageOf(err, editingId ? "Hizmet güncellenemedi." : "Hizmet eklenemedi."));
    } finally {
      setSaving(false);
    }
  }

  async function handleToggleStatus(s: BusinessService) {
    if (!businessId) return;
    const next: ServiceStatus = s.status === "ACTIVE" ? "INACTIVE" : "ACTIVE";
    setBusyId(s.id);
    try {
      await updateService(businessId, s.id, { status: next });
      toast.success(next === "ACTIVE" ? "Hizmet yeniden aktif." : "Hizmet pasife alındı; yeni randevularda çıkmaz.");
      list.reload();
    } catch (err) {
      toast.error(messageOf(err, "Hizmet durumu değiştirilemedi."));
    } finally {
      setBusyId(null);
    }
  }

  async function handleDelete(s: BusinessService) {
    if (!businessId) return;
    const ok = await confirmDialog({
      title: "Hizmeti sil",
      description:
        `"${s.name}" listelerden kaldırılır. Geçmiş randevu ve paketler silinmez, ama bu randevularda ` +
        "hizmet adı artık görünmeyebilir. Yalnızca yeni randevulara kapatmak için Pasife al'ı kullanın.",
      confirmLabel: "Sil",
      cancelLabel: "Vazgeç",
    });
    if (!ok) return;
    setBusyId(s.id);
    try {
      await deleteService(businessId, s.id);
      toast.success("Hizmet silindi.");
      list.reload();
    } catch (err) {
      toast.error(messageOf(err, "Hizmet silinemedi."));
    } finally {
      setBusyId(null);
    }
  }

  const statusFilter = list.filters.status || "ALL";
  const filtersActive = !!(list.search || list.filters.status);

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-2xl font-semibold tracking-tight text-ink">Hizmetler</h1>
          <p className="text-sm text-ink-muted">
            Randevu, fatura ve online rezervasyonda seçilen hizmetler. Hangi çalışanın yaptığını{" "}
            <Link href="/staff" className="text-accent-text underline-offset-2 hover:underline">
              Çalışanlar
            </Link>{" "}
            sayfasından atayın.
          </p>
        </div>
        {!showForm && (
          <Can level="manage">
            <Button className="gap-2" onClick={openCreate}>
              <Plus className="h-4 w-4" /> Yeni hizmet
            </Button>
          </Can>
        )}
      </div>

      <PermissionNote level="manage" />

      {showForm && (
        <Can level="manage">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">{editingId ? "Hizmeti düzenle" : "Yeni hizmet"}</CardTitle>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleSubmit} className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div className="flex flex-col gap-1.5">
                  <Label htmlFor="svc-name">Ad</Label>
                  <Input id="svc-name" required minLength={2} maxLength={150} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
                </div>
                <div className="flex flex-col gap-1.5">
                  <Label htmlFor="svc-category">Kategori</Label>
                  <Input id="svc-category" maxLength={100} placeholder="Örn: Saç, Cilt bakımı" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} />
                </div>
                <div className="flex flex-col gap-1.5">
                  <Label htmlFor="svc-duration">Süre (dakika)</Label>
                  <Input id="svc-duration" type="number" min={1} step={1} inputMode="numeric" value={form.duration_minutes} onChange={(e) => setForm({ ...form, duration_minutes: e.target.value })} />
                </div>
                <div className="flex flex-col gap-1.5">
                  <Label htmlFor="svc-price">Fiyat (₺)</Label>
                  <Input id="svc-price" type="number" min={0} step="0.01" inputMode="decimal" required value={form.price} onChange={(e) => setForm({ ...form, price: e.target.value })} />
                </div>
                <div className="flex flex-col gap-1.5 sm:col-span-2">
                  <Label htmlFor="svc-description">Açıklama</Label>
                  <textarea
                    id="svc-description"
                    rows={3}
                    value={form.description}
                    onChange={(e) => setForm({ ...form, description: e.target.value })}
                    className="w-full rounded-md border border-border bg-surface px-3 py-2 text-sm text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  />
                </div>
                <div className="flex flex-col gap-1.5">
                  <Label htmlFor="svc-status">Durum</Label>
                  <Select id="svc-status" value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value as ServiceStatus })}>
                    <option value="ACTIVE">Aktif</option>
                    <option value="INACTIVE">Pasif (yeni randevularda çıkmaz)</option>
                  </Select>
                </div>
                <div className="flex items-end gap-2">
                  <Button type="button" variant="outline" className="flex-1" onClick={() => setShowForm(false)}>
                    Vazgeç
                  </Button>
                  <Button type="submit" className="flex-1" disabled={saving}>
                    {saving ? "Kaydediliyor..." : editingId ? "Kaydet" : "Ekle"}
                  </Button>
                </div>
              </form>
            </CardContent>
          </Card>
        </Can>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-56 flex-1">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-muted" aria-hidden />
          <Input className="pl-9" placeholder="Ad veya kategori..." aria-label="Hizmet ara" value={list.searchInput} onChange={(e) => list.setSearchInput(e.target.value)} />
        </div>
        <Select
          aria-label="Durum"
          className="w-40"
          value={statusFilter}
          onChange={(e) => list.setFilter("status", e.target.value === "ALL" ? "" : e.target.value)}
        >
          <option value="ALL">Tüm durumlar</option>
          <option value="ACTIVE">Aktif</option>
          <option value="INACTIVE">Pasif</option>
        </Select>
      </div>

      {list.error && <p className="text-sm text-danger">{list.error}</p>}

      {list.initialLoading ? (
        <p className="text-sm text-ink-muted">Yükleniyor...</p>
      ) : (
        <div className={cn("flex flex-col gap-3 transition-opacity", list.loading && "opacity-60")} aria-busy={list.loading}>
          {list.items.length === 0 && !list.loading && !list.error && (
            <p className="text-sm text-ink-muted">
              {filtersActive
                ? `${list.search ? `"${list.search}" için ` : "Bu filtreyle "}hizmet bulunamadı.`
                : "Henüz hizmet yok. Randevu ve online rezervasyon için önce hizmet ekleyin."}
            </p>
          )}
          {list.items.map((s) => (
            <Card key={s.id} className={cn(s.status === "INACTIVE" && "opacity-75")}>
              <CardContent className="flex flex-wrap items-center justify-between gap-4 p-4">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <ListChecks className="h-4 w-4 shrink-0 text-ink-muted" aria-hidden />
                    <span className="font-medium text-ink">{s.name}</span>
                    {s.category && <span className="rounded bg-surface px-1.5 py-0.5 text-xs text-ink-muted">{s.category}</span>}
                    <span
                      className={cn(
                        "rounded-full px-2 py-0.5 text-xs font-medium",
                        s.status === "ACTIVE" ? "bg-success-soft text-success" : "bg-surface text-ink-muted"
                      )}
                    >
                      {s.status === "ACTIVE" ? "Aktif" : "Pasif"}
                    </span>
                  </div>
                  {s.description && <p className="mt-1 line-clamp-2 text-sm text-ink-muted">{s.description}</p>}
                </div>
                <div className="flex items-center gap-4 text-sm tabular-nums">
                  <span className="flex items-center gap-1 text-ink-muted">
                    <Clock className="h-3.5 w-3.5" aria-hidden />
                    {s.duration_minutes ? `${s.duration_minutes} dk` : "—"}
                    <span className="sr-only">süre</span>
                  </span>
                  <span className="font-medium text-ink">{formatCurrency(Number(s.price))}</span>
                </div>
                {/* Yetkisizde işlem grubu hiç çizilmez; boşluk kalmaz. */}
                <Can level="manage">
                  <div className="flex items-center gap-1">
                    <Button
                      variant="ghost"
                      size="sm"
                      className="gap-1"
                      disabled={busyId === s.id}
                      onClick={() => handleToggleStatus(s)}
                    >
                      <Power className="h-4 w-4" aria-hidden />
                      {s.status === "ACTIVE" ? "Pasife al" : "Aktif et"}
                    </Button>
                    <Button variant="ghost" size="icon" aria-label={`${s.name} hizmetini düzenle`} onClick={() => openEdit(s)}>
                      <Pencil className="h-4 w-4" />
                    </Button>
                    <Button variant="ghost" size="icon" aria-label={`${s.name} hizmetini sil`} disabled={busyId === s.id} onClick={() => handleDelete(s)}>
                      <Trash2 className="h-4 w-4 text-danger" />
                    </Button>
                  </div>
                </Can>
              </CardContent>
            </Card>
          ))}
          {list.total > 0 && (
            <Pagination page={list.page} pageCount={list.pageCount} total={list.total} loading={list.loading} onPageChange={list.setPage} />
          )}
        </div>
      )}
    </div>
  );
}
