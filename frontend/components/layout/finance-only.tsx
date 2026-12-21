"use client";

import { Lock } from "lucide-react";
import { can, type AccessLevel } from "@/lib/access";
import { useMyAccess } from "@/lib/use-my-access";

/**
 * Yalnızca belirli bir erişim seviyesine açık sayfalar. Rol yüklenene kadar
 * içerik oluşturulmaz; böylece yetkisiz kullanıcı için arka planda 403 alacak
 * istekler de gitmez. Backend aynı kuralı ayrıca uygular (require_finance /
 * require_admin). Doğrudan URL ile gelen yetkisiz kullanıcı "erişim yok" görür.
 */
function AccessOnly({ level, children }: { level: AccessLevel; children: React.ReactNode }) {
  const access = useMyAccess();

  if (access === null) {
    return <p className="text-sm text-ink-muted">Yükleniyor...</p>;
  }
  if (!can(access, level)) {
    return (
      <div
        role="alert"
        className="mx-auto flex max-w-md flex-col items-center gap-3 rounded-lg border border-border bg-surface-elevated px-6 py-12 text-center"
      >
        <span className="flex h-10 w-10 items-center justify-center rounded-full bg-surface text-ink-muted">
          <Lock className="h-5 w-5" aria-hidden="true" />
        </span>
        <h1 className="font-display text-lg font-semibold text-ink">Bu sayfaya erişiminiz yok</h1>
        <p className="text-sm text-ink-muted">Bu sayfa yalnızca işletme sahibi ve yöneticilere açıktır.</p>
      </div>
    );
  }
  return <>{children}</>;
}

/** Finans sayfaları: can_view_finance (sahip, yönetici). */
export function FinanceOnly({ children }: { children: React.ReactNode }) {
  return <AccessOnly level="finance">{children}</AccessOnly>;
}

/** Yönetim sayfaları (denetim günlüğü): can(access, "manage") (sahip, yönetici). */
export function ManageOnly({ children }: { children: React.ReactNode }) {
  return <AccessOnly level="manage">{children}</AccessOnly>;
}
