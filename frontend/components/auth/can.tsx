"use client";

import { cloneElement, isValidElement, useId, type ReactElement, type ReactNode, type SyntheticEvent } from "react";
import { Lock } from "lucide-react";
import { ACCESS_REASONS, type AccessLevel } from "@/lib/access";
import { useCan } from "@/lib/use-my-access";
import { cn } from "@/lib/utils";

/*
 * Rol bazlı gizleme/devre dışı bırakma TEK yerden yapılır: sayfalar
 * `<Can level="...">`, `<PermissionNote>` ve `useCan(...)` kullanır, kendi
 * rol karşılaştırmasını yazmaz. Bu yalnızca arayüz kolaylığıdır; yetki
 * kontrolünün asıl yeri backend'dir (bkz. lib/access.ts).
 */

type InteractiveProps = {
  className?: string;
  onClick?: (event: SyntheticEvent) => void;
  "aria-describedby"?: string;
};

interface CanProps {
  level: AccessLevel;
  /**
   * hide (varsayılan): yetkisizse hiç çizilmez; yer kaplamaz.
   * disable: yetkisizse odaklanabilir ama işlemez (aria-disabled), nedeni
   * ekran okuyucuya aria-describedby ile, fareyle bakana title ile söylenir.
   */
  mode?: "hide" | "disable";
  /** hide modunda yetkisizse yerine gösterilecek içerik (ör. salt okunur değer). */
  fallback?: ReactNode;
  children: ReactNode;
}

export function Can({ level, mode = "hide", fallback = null, children }: CanProps) {
  const allowed = useCan(level);
  const reasonId = useId();

  if (allowed) return <>{children}</>;
  if (mode === "hide" || !isValidElement(children)) return <>{fallback}</>;

  const child = children as ReactElement<InteractiveProps>;
  const reason = ACCESS_REASONS[level];
  const block = (event: SyntheticEvent) => {
    event.preventDefault();
    event.stopPropagation();
  };
  return (
    <>
      {cloneElement(child, {
        "aria-disabled": true,
        "aria-describedby": cn(child.props["aria-describedby"], reasonId) || undefined,
        title: reason,
        onClick: block,
        className: cn(child.props.className, "cursor-not-allowed opacity-50"),
      } as Partial<InteractiveProps> & { "aria-disabled": boolean; title: string })}
      <span id={reasonId} className="sr-only">
        {reason}
      </span>
    </>
  );
}

/**
 * Salt okunur gösterilen bir bölümün (ayar formu vb.) başına konan tek açıklama.
 * Yetki varsa hiçbir şey çizmez. role="note": ekran okuyucu bölüme girerken okur.
 */
export function PermissionNote({ level, className }: { level: AccessLevel; className?: string }) {
  const allowed = useCan(level);
  if (allowed) return null;
  return (
    <p
      role="note"
      className={cn(
        "flex items-center gap-2 rounded-md border border-border bg-surface px-3 py-2 text-sm text-ink-muted",
        className
      )}
    >
      <Lock className="h-4 w-4 shrink-0" aria-hidden="true" />
      {ACCESS_REASONS[level]} Bu bölüm sizin için salt okunur.
    </p>
  );
}
