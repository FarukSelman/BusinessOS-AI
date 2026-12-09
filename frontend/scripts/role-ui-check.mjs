// Rol bazlı arayüz kontrolü: dört rol x beş temsilci sayfa.
//
// Backend'i ve veritabanını açmadan çalışır: API (NEXT_PUBLIC_API_URL) Playwright
// içinde taklit edilir, yalnızca `next dev` gerekir. Burada sınanan şey
// ARAYÜZDÜR (hangi düğme kime görünür); yetkinin kendisi backend testlerinde.
//
//   npx next dev -p 3000           (ayrı terminalde)
//   node scripts/role-ui-check.mjs [http://localhost:3000] [http://localhost:8000]

import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const APP = process.argv[2] ?? "http://localhost:3000";
const API = process.argv[3] ?? "http://localhost:8000";
const BIZ = "00000000-0000-0000-0000-0000000000b1";
const ME = "00000000-0000-0000-0000-0000000000a1";
const now = "2026-12-01T10:00:00Z";

const ROLES = ["VIEWER", "EMPLOYEE", "ADMIN", "OWNER"];
const MANAGE = new Set(["ADMIN", "OWNER"]);

function fixtures(role) {
  const user = (id, first, email) => ({ id, first_name: first, last_name: "Test", email });
  const business = { id: BIZ, name: "Test İşletme", slug: "test" };
  return {
    [`/api/v1/businesses/${BIZ}/me`]: { role, can_view_finance: MANAGE.has(role) },
    "/api/v1/auth/me": { ...user(ME, "Ben", "ben@example.com"), is_superadmin: false },
    [`/api/v1/businesses/${BIZ}/customers`]: [
      { id: "c1", business_id: BIZ, name: "Ayşe Müşteri", email: null, phone: "5550000000", notes: null, status: "ACTIVE", created_at: now, updated_at: now, tags: [], completed_visits: 2 },
    ],
    [`/api/v1/businesses/${BIZ}/branches`]: [
      { id: "b1", business_id: BIZ, name: "Merkez", address: null, phone: null, email: null, is_main: true, is_active: true, working_hours: null, created_at: now, updated_at: now },
    ],
    [`/api/v1/businesses/${BIZ}/loyalty/rules`]: { id: "l1", business_id: BIZ, points_per_currency: 1, min_spend_for_earn: 0, points_value_in_currency: 0.1, min_points_for_spend: 100, expiry_days: null, is_active: true, created_at: now, updated_at: now },
    [`/api/v1/businesses/${BIZ}/reminders/configs`]: [
      { id: "r1", business_id: BIZ, channel: "EMAIL", hours_before: 24, message_template: "Yarın randevunuz var.", is_active: true, created_at: now, updated_at: now },
    ],
    [`/api/v1/businesses/${BIZ}/reminders/whatsapp`]: { mode: "live", message: "", template_body: "" },
    [`/api/v1/businesses/${BIZ}/memberships`]: [
      { id: "m1", role, user: user(ME, "Ben", "ben@example.com"), business, created_at: now },
      { id: "m2", role: role === "OWNER" ? "EMPLOYEE" : "OWNER", user: user("u2", "Diğer", "diger@example.com"), business, created_at: now },
      { id: "m3", role: "VIEWER", user: user("u3", "Üçüncü", "ucuncu@example.com"), business, created_at: now },
    ],
  };
}

async function mockApi(page, role) {
  const data = fixtures(role);
  await page.route(`${API}/**`, (route) => {
    const req = route.request();
    if (req.method() !== "GET") return route.fulfill({ status: 403, json: { detail: "test: yazma yok" } });
    const path = new URL(req.url()).pathname;
    const body = data[path] ?? [];
    const count = Array.isArray(body) ? body.length : 0;
    return route.fulfill({ status: 200, json: body, headers: { "X-Total-Count": String(count), "Access-Control-Expose-Headers": "X-Total-Count" } });
  });
}

// Her satır: [sayfa, açıklama, rol -> beklenen, locator kurucu, ölçüm]
const visible = async (loc) => (await loc.count()) > 0 && (await loc.first().isVisible());
const CHECKS = [
  ["/customers", "Yeni müşteri", (r) => r !== "VIEWER", (p) => p.getByRole("button", { name: "Yeni müşteri" })],
  ["/customers", "Düzenle", (r) => r !== "VIEWER", (p) => p.getByRole("button", { name: "Düzenle" })],
  ["/customers", "Sil", (r) => MANAGE.has(r), (p) => p.getByRole("button", { name: "Sil" })],
  ["/customers", "Durum düğmesi (Aktif)", (r) => r !== "VIEWER", (p) => p.getByRole("button", { name: "Aktif" })],
  ["/branches", "Yeni Şube Ekle", (r) => MANAGE.has(r), (p) => p.getByRole("button", { name: "Yeni Şube Ekle" })],
  ["/branches", "Şube sil", (r) => MANAGE.has(r), (p) => p.getByRole("button", { name: "Merkez şubesini sil" })],
  ["/branches", "Salt okunur notu", (r) => !MANAGE.has(r), (p) => p.getByRole("note")],
  ["/loyalty", "Kural Düzenle (etkin)", (r) => MANAGE.has(r), (p) => p.locator('button:not([aria-disabled="true"])', { hasText: /^Düzenle$/ })],
  ["/loyalty", "Kural Düzenle (aria-disabled)", (r) => !MANAGE.has(r), (p) => p.locator('button[aria-disabled="true"]', { hasText: /^Düzenle$/ })],
  ["/loyalty", "Puan Ekle", (r) => r !== "VIEWER", (p) => p.getByRole("button", { name: "Puan Ekle" })],
  ["/loyalty", "Düzeltme", (r) => MANAGE.has(r), (p) => p.getByRole("button", { name: "Düzeltme" })],
  ["/reminder-settings", "Yeni hatırlatma", (r) => MANAGE.has(r), (p) => p.getByRole("button", { name: "Yeni hatırlatma" })],
  ["/reminder-settings", "Hatırlatma sil", (r) => MANAGE.has(r), (p) => p.getByRole("button", { name: "Sil" })],
  ["/reminder-settings", "Salt okunur durum (Aktif)", (r) => !MANAGE.has(r), (p) => p.getByText("Aktif", { exact: true })],
  ["/team", "Davet gönder", (r) => r === "OWNER", (p) => p.getByRole("heading", { name: "Davet gönder" })],
  ["/team", "Rol değiştir", (r) => MANAGE.has(r), (p) => p.getByRole("combobox", { name: "ucuncu@example.com rolü" })],
  ["/team", "Üye çıkar", (r) => r === "OWNER", (p) => p.getByRole("button", { name: "ucuncu@example.com üyesini çıkar" })],
];

const browser = await chromium.launch();
let failures = 0;
const rows = [];
for (const role of ROLES) {
  const context = await browser.newContext();
  await context.addInitScript(([biz]) => {
    localStorage.setItem("access_token", "test");
    localStorage.setItem("refresh_token", "test");
    localStorage.setItem("active_business_id", biz);
  }, [BIZ]);
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await mockApi(page, role);

  for (const path of [...new Set(CHECKS.map((c) => c[0]))]) {
    await page.goto(APP + path, { waitUntil: "networkidle" });
    await page.getByRole("heading", { level: 1 }).first().waitFor({ timeout: 30000 });
    await page.waitForTimeout(400); // rol (/me) yanıtından sonraki çizim

    for (const [p, label, expect, find] of CHECKS.filter((c) => c[0] === path)) {
      const want = expect(role);
      const got = await visible(find(page));
      const ok = want === got;
      if (!ok) failures++;
      rows.push(`${ok ? "OK  " : "FAIL"} ${role.padEnd(8)} ${p.padEnd(19)} ${label.padEnd(30)} beklenen=${want ? "görünür" : "yok"} gerçek=${got ? "görünür" : "yok"}`);
    }

    // Devre dışı öğe: nedeni aria-describedby ile bağlı ve ekran okuyucu metni dolu mu?
    if (path === "/loyalty" && !MANAGE.has(role)) {
      const btn = page.locator('button[aria-disabled="true"]', { hasText: /^Düzenle$/ }).first();
      const id = await btn.getAttribute("aria-describedby");
      const reason = id ? await page.locator(`[id="${id}"]`).textContent() : null;
      const ok = !!reason && reason.includes("yalnızca işletme sahibi ve yöneticilere");
      await btn.click({ force: true });
      const opened = await visible(page.getByRole("button", { name: "Kaydet" }));
      if (!ok || opened) failures++;
      rows.push(`${ok && !opened ? "OK  " : "FAIL"} ${role.padEnd(8)} /loyalty            aria-describedby nedeni + tıklama engeli  "${reason}" açıldı=${opened}`);
    }
  }
  if (errors.length) {
    failures++;
    rows.push(`FAIL ${role} sayfa hataları: ${errors.join(" | ")}`);
  }
  await context.close();
}
await browser.close();
console.log(rows.join("\n"));
console.log(failures ? `\n${failures} kontrol başarısız` : `\nTüm ${rows.length} kontrol geçti`);
process.exit(failures ? 1 : 0);
