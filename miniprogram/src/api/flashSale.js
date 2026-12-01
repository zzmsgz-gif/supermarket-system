import { request } from './request'

// 公开秒杀列表（permitAll，带 JWT 时返回我的占用情况）
export function listFlashSales() {
  return request('/flash-sales', { auth: false })
}

// 带登录态的秒杀列表：详情页用它拿 `myRemainingQuota / myBoughtQuantity` 判断「我是否已买满」。
// 未登录时 authHeader() 里没有 token，后端按游客返回（myRemainingQuota = null = 不限购），
// 所以游客调它也是安全的，不会 401。
export function listFlashSalesMine() {
  return request('/flash-sales', { auth: true })
}
