/**
 * 浏览器访客 ID。
 *
 * 公网 demo 没有登录体系，服务端用它给会话按浏览器分桶，避免所有访客
 * 共用一份历史。存 localStorage；换浏览器/清缓存就是新访客。
 */
const STORAGE_KEY = "ecom-visitor-id";

export function getVisitorId(): string {
  if (typeof localStorage === "undefined") return "";
  let id = localStorage.getItem(STORAGE_KEY);
  if (!id) {
    id =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID()
        : `visitor-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    localStorage.setItem(STORAGE_KEY, id);
  }
  return id;
}
