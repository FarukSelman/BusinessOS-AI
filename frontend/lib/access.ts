import type { MyBusinessAccess } from "./api";

/**
 * Panelde bir düğmeyi/formu kimin görebileceği. Yalnızca ARAYÜZ KOLAYLIĞIDIR:
 * asıl koruma backend'dedir (app/shared/security/business.py ve
 * permission_matrix.py). Buradaki her seviye oradaki bir kuralın aynasıdır;
 * backend'de bir kural değişirse burası da güncellenmelidir.
 *
 *   write   -> izleyici dışındaki herkes          (get_business_membership, require_staff)
 *   manage  -> sahip ve yönetici                  (require_admin, ilgili require_permission'lar)
 *   finance -> backend'in verdiği can_view_finance (require_finance)
 *   owner   -> yalnızca sahip                     (require_owner, MEMBERSHIP_DELETE)
 */
export type AccessLevel = "write" | "manage" | "finance" | "owner";

/** Yetki yokken gösterilen/ekran okuyucuya duyurulan neden; backend'in 403 metinleriyle aynı. */
export const ACCESS_REASONS: Record<AccessLevel, string> = {
  write: "İzleyici rolü değişiklik yapamaz.",
  manage: "Bu işlem yalnızca işletme sahibi ve yöneticilere açıktır.",
  finance: "Bu işlem yalnızca işletme sahibi ve yöneticilere açıktır.",
  owner: "Bu işlem yalnızca işletme sahibine açıktır.",
};

/**
 * Rol henüz yüklenmediyse (null) yetki yok sayılır: bir an görünüp kaybolan
 * düğme, bir an görünmeyen düğmeden daha yanıltıcıdır.
 */
export function can(access: MyBusinessAccess | null, level: AccessLevel): boolean {
  if (!access) return false;
  switch (level) {
    case "write":
      return access.role !== "VIEWER";
    case "manage":
      return access.role === "OWNER" || access.role === "ADMIN";
    case "finance":
      return access.can_view_finance === true;
    case "owner":
      return access.role === "OWNER";
  }
}
