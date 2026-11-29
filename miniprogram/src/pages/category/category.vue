<template>
  <view class="cat">
    <!-- 顶栏：搜索入口（深绿底，与首页头部同色系） -->
    <view class="topbar">
      <view class="search" @click="goSearch">
        <view class="s-lens"></view>
        <text class="s-ph">搜索商品</text>
      </view>
    </view>

    <view class="body">
      <!-- 左侧一级分类 -->
      <scroll-view
        scroll-y
        class="side"
        :scroll-into-view="sideIntoView"
        :scroll-with-animation="true"
        :show-scrollbar="false"
      >
        <!-- 会员专区（虚拟分类，id=-1）：只列标了专属会员价的商品。
             放在最前面 —— 会员折扣是这套小程序的主打卖点，不该埋在一堆分类下面 -->
        <view
          id="side--1"
          class="side-item side-vip"
          :class="{ on: activeId === VIP_ZONE_ID }"
          @click="pick(VIP_ZONE_ID)"
        >
          <text class="side-t">会员专区</text>
        </view>
        <view
          v-for="c in categories"
          :key="c.id"
          :id="'side-' + c.id"
          class="side-item"
          :class="{ on: c.id === activeId }"
          @click="pick(c.id)"
        >
          <text class="side-t">{{ c.name }}</text>
        </view>
        <view class="side-pad"></view>
      </scroll-view>

      <!-- 右侧商品 -->
      <scroll-view
        scroll-y
        class="main"
        :lower-threshold="90"
        :show-scrollbar="false"
        @scrolltolower="loadMore"
      >
        <view class="main-head">
          <text class="main-t">{{ activeName }}</text>
          <text class="main-count" v-if="total">{{ total }} 件</text>
        </view>

        <view class="grid">
          <view v-for="p in products" :key="p.id" class="pcard" @click="goDetail(p.id)">
            <view class="p-cover-wrap">
              <image class="p-cover" :src="fullUrl(p.coverUrl)" mode="aspectFill" />
              <!-- 图区角标横排（与 PC .badge-row / 首页完全一致）：省¥X → 热 → 新 → 会员价。
                   不含后台 tags（类目/卖点词）—— PC 卡片从不显示它们，2026-11-25 按要求去掉。
                   必须 flex 横排 —— 各自 absolute 在左上会互相叠盖，只剩最后一个可见 -->
              <view class="p-badge-row" v-if="pcardBadges(p).length">
                <text
                  class="p-badge"
                  v-for="b in pcardBadges(p)"
                  :key="b.k"
                  :class="'p-badge-' + b.k"
                >{{ b.t }}</text>
              </view>
              <!-- 活动标签（满减/折扣）：右下，且只有限定了分类/单品的活动才标 -->
              <view class="p-activity" v-if="activityTagOf(activities, p)">{{ activityTagOf(activities, p) }}</view>
              <view class="p-soldout" v-if="(p.stock || 0) <= 0">
                <text class="p-soldout-t">售罄</text>
              </view>
            </view>
            <view class="p-body">
              <text class="p-name">{{ p.name }}</text>
              <!-- 价格行：实付价在左、「＋」吸到右边缘（与 PC .price-line 的关系一致）。
                   ⚠️ 分类页卡片只有 246rpx 宽（3 列），塞不下「价+划线+折标+＋」一行，
                   所以划线价与折标保留在第二行 —— 这是宽度物理限制，不是偷懒。 -->
              <view class="p-price-row">
                <text class="p-price">¥{{ (memberView(p) && memberView(p).price) || p.price }}</text>
                <view
                  class="p-add"
                  :class="{ 'p-add-off': (p.stock || 0) <= 0, 'p-add-pop': popId === p.id }"
                  @click.stop="quickAdd(p)"
                >
                  <text class="p-add-ico">{{ (p.stock || 0) <= 0 ? '·' : '+' }}</text>
                </view>
              </view>
              <!-- 第二行：划线价 + 会员折标（对齐 PC，窄卡分行）。
                   划线价按身份取：会员 → 划「售价」（实付基于售价打折，基准必须一致）；
                   非会员 → 划「吊牌原价」。混用会让「省多少」对不上 -->
              <view class="p-price-sub" v-if="memberView(p) || showOrigin(p)">
                <text class="p-origin" v-if="memberView(p)">¥{{ p.price }}</text>
                <text class="p-origin" v-else-if="showOrigin(p)">¥{{ p.originalPrice }}</text>
                <text class="p-vip" v-if="memberView(p)">{{ memberLabel(memberView(p)) }}</text>
              </view>
              <!-- 信息行：已售 + 评分（带条数），对齐 PC .meta-line -->
              <view class="p-meta">
                <text class="p-sales">{{ salesText(p) }}</text>
                <text class="p-rate" v-if="ratingOf(p.id)"
                  >★{{ ratingOf(p.id).text }}<text class="p-rate-n">({{ ratingOf(p.id).count }})</text></text
                >
              </view>
            </view>
          </view>
        </view>

        <EmptyState
          v-if="!loading && !products.length"
          icon="🧺"
          title="该分类暂无商品"
          desc="换个分类看看，或回首页逛逛"
        />
        <view class="list-tip" v-else>{{ loading ? '加载中…' : (noMore ? '没有更多了' : '上拉加载更多') }}</view>
      </scroll-view>
    </view>

    <!-- 加购后的底部轻提示条（与首页一致）：3 秒自动收起，可直接去购物车结算 -->
    <view class="cart-tip" :class="{ show: cartTipVisible }" @click="goCartFromTip">
      <view class="cart-tip-left">
        <text class="cart-tip-emoji">🛒</text>
        <text class="cart-tip-text">已加入购物车<text class="cart-tip-count">（{{ cartTipCount }} 件）</text></text>
      </view>
      <text class="cart-tip-action">去结算 ›</text>
    </view>
  </view>
</template>

<script setup>
import { ref, computed, onUnmounted } from 'vue'
import { onLoad, onPullDownRefresh } from '@dcloudio/uni-app'
import { listCategories, listProducts } from '@/api/product'
import { addToCart, getCart } from '@/api/cart'
import { syncCartBadge } from '@/utils/cartBadge'
import { requireLogin } from '@/utils/authGuard'
import { fullUrl } from '@/config'
import EmptyState from '@/components/EmptyState/EmptyState.vue'
import { ensureMemberProfile, memberView, memberLabel } from '@/utils/memberPrice'
import { listActiveActivities } from '@/api/activity'
// 图区角标（类目标签/省¥X/热/新/会员价）与活动标签：与首页、PC 卡片同一套口径
import { pcardBadges, activityTagOf } from '@/utils/productBadge'
import { ensureRatings, ratingOf } from '@/utils/productRating'

const PAGE_SIZE = 20
// 进行中的营销活动（卡片右下角活动标签用）：与首页、PC 同口径（全场活动不显示）
const activities = ref([])

const categories = ref([])
const activeId = ref(null)
const products = ref([])
const total = ref(0)
const page = ref(1)
const loading = ref(false)
const noMore = ref(false)
const sideIntoView = ref('')
const addingId = ref(null)
// 加号动画 + 加购轻提示条（与首页同一套交互）
const popId = ref(null)
const cartTipVisible = ref(false)
const cartTipCount = ref(0)
let cartTipTimer = null
let startCategoryId = null

// 会员专区是虚拟分类（后端没有这条记录），用一个不会与真实分类 id 冲突的负数标记
const VIP_ZONE_ID = -1

const activeName = computed(() => {
  if (activeId.value === VIP_ZONE_ID) return '会员专区'
  const hit = categories.value.find((c) => c.id === activeId.value)
  return hit ? hit.name : '全部商品'
})

function showOrigin(p) {
  return p.originalPrice != null && Number(p.originalPrice) > Number(p.price || 0)
}

/** 商品卡卖点标签已并入图区角标行（utils/productBadge.pcardBadges），原 tagOf 不再需要 */

function salesText(p) {
  const n = Number(p.sales || 0)
  if (!n) return '新品上架'
  if (n >= 10000) return '已售 ' + (n / 10000).toFixed(1) + '万'
  return '已售 ' + n
}

async function loadPage(target) {
  if (loading.value) return
  loading.value = true
  try {
    // 会员专区：不传 categoryId，改传 memberOnly=true（后端按 member_price > 0 筛）
    const params = { page: target, size: PAGE_SIZE }
    if (activeId.value === VIP_ZONE_ID) params.memberOnly = true
    else params.categoryId = activeId.value
    const res = await listProducts(params)
    const items = (res && res.items) || []
    total.value = (res && res.total) || 0
    products.value = target === 1 ? items : products.value.concat(items)
    page.value = target
    noMore.value = products.value.length >= total.value || items.length < PAGE_SIZE
  } catch (e) {
    // 单个分类加载失败不该让整页白屏，保留已加载内容
    noMore.value = true
  } finally {
    loading.value = false
  }
}

async function pick(id, force) {
  if (!force && id === activeId.value) return
  activeId.value = id
  sideIntoView.value = ''
  // 下一帧再设 scroll-into-view，否则同值不会触发滚动
  setTimeout(() => { sideIntoView.value = 'side-' + id }, 30)
  products.value = []
  total.value = 0
  page.value = 1
  noMore.value = false
  await loadPage(1)
}

function loadMore() {
  if (!loading.value && !noMore.value) loadPage(page.value + 1)
}

async function loadCategories() {
  ensureMemberProfile()   // 会员价：与首页/详情共用同一份 profile
  ensureRatings()         // 评分：一次拉全量聚合，卡片共用（失败静默，卡上只是不显示星级）
  // 活动标签单独并行拉：失败只影响右下角标签，不影响分类骨架
  listActiveActivities()
    .then((list) => { activities.value = Array.isArray(list) ? list : [] })
    .catch(() => {})
  const cats = await listCategories()
  categories.value = cats || []
  const wanted = startCategoryId || (categories.value[0] && categories.value[0].id)
  if (wanted) await pick(wanted, true)
}

async function quickAdd(p) {
  if (addingId.value) return
  // 游客点加号 → 弹「需要登录」，取消就留在列表继续逛
  if (!requireLogin('加入购物车')) return
  if ((p.stock || 0) <= 0) {
    uni.showToast({ title: '这件已售罄，看看别的', icon: 'none' })
    return
  }
  addingId.value = p.id
  // 加号弹一下（460ms 后清 class，下次点击才能重播）
  popId.value = p.id
  setTimeout(() => { if (popId.value === p.id) popId.value = null }, 460)
  try {
    await addToCart(p.id, 1, '')
    const n = await refreshCartBadge()
    showCartTip(n)
  } catch (err) {
    uni.showToast({ title: (err && err.message) || '加购失败，请重试', icon: 'none' })
  } finally {
    addingId.value = null
  }
}

/** 底部轻提示条：3 秒自动收起；连续加购只刷新数字并重置计时 */
function showCartTip(count) {
  cartTipCount.value = Number(count) || 1
  cartTipVisible.value = true
  if (cartTipTimer) clearTimeout(cartTipTimer)
  cartTipTimer = setTimeout(() => { cartTipVisible.value = false }, 3000)
}

function goCartFromTip() {
  cartTipVisible.value = false
  if (cartTipTimer) { clearTimeout(cartTipTimer); cartTipTimer = null }
  uni.switchTab({ url: '/pages/cart/cart' })
}

// 购物车角标统一走 utils/cartBadge（全局唯一实现）
const refreshCartBadge = () => syncCartBadge(true)

function goSearch() {
  uni.navigateTo({ url: '/pages/search/search' })
}

function goDetail(id) {
  uni.navigateTo({ url: '/pages/product/detail?id=' + id })
}

onLoad((options) => {
  // 首页「会员专区 → 查看全部」带 vip=1 进来：直接选中会员专区，别让用户自己在侧栏找
  startCategoryId = options && options.categoryId
    ? Number(options.categoryId)
    : (options && options.vip ? VIP_ZONE_ID : null)
  loadCategories()
  refreshCartBadge()
})

onUnmounted(() => {
  if (cartTipTimer) { clearTimeout(cartTipTimer); cartTipTimer = null }
})

// 下拉刷新：复用各页已有的 load（它们本身就是「重置到第一页」的语义）。
// 必须写在 finally 里收掉刷新动画，否则请求失败时下拉圈会一直转。
onPullDownRefresh(async () => {
  try {
    await loadCategories()
    await loadPage(1)
  } finally {
    uni.stopPullDownRefresh()
  }
})

</script>

<style scoped>
.cat {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: #FAF8F3;
}

/* ---------- 顶栏 ---------- */
.topbar {
  background: #0F6E56;
  padding: 16rpx 24rpx 18rpx;
}
.search {
  display: flex;
  align-items: center;
  height: 64rpx;
  background: #ffffff;
  border-radius: 32rpx;
  padding: 0 22rpx;
}
.s-lens {
  width: 20rpx;
  height: 20rpx;
  border: 3rpx solid #9CA3AF;
  border-radius: 50%;
  margin-right: 14rpx;
}
.s-ph {
  font-size: 26rpx;
  color: #9CA3AF;
}

/* ---------- 左右分栏 ---------- */
.body {
  display: flex;
  flex: 1;
  min-height: 0;
}
.side {
  width: 180rpx;
  height: 100%;
  background: #F1EFE8;
}
.side-item {
  padding: 28rpx 16rpx;
  text-align: center;
  border-left: 6rpx solid transparent;
}
.side-item.on {
  background: #FAF8F3;
  border-left-color: #0F6E56;
}
.side-t {
  font-size: 25rpx;
  color: #5F5E5A;
  line-height: 1.3;
}
.side-item.on .side-t {
  color: #0F6E56;
  font-weight: 500;
}
/* 会员专区：用浅金底+加粗跟普通分类区分，一眼能看出是特殊入口 */
.side-vip {
  background: linear-gradient(90deg, #FFF7E6, #FFFFFF);
}
.side-vip .side-t {
  color: #8A5A00;
  font-weight: 500;
}
.side-vip.on {
  background: #FFF3DC;
  border-left-color: #C8912E;
}
.side-vip.on .side-t {
  color: #8A5A00;
  font-weight: 600;
}
.side-pad {
  height: 40rpx;
}

.main {
  flex: 1;
  height: 100%;
  padding: 0 20rpx;
}
.main-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  padding: 20rpx 4rpx 12rpx;
}
.main-t {
  font-size: 28rpx;
  color: #111827;
  font-weight: 500;
}
.main-count {
  font-size: 21rpx;
  color: #9CA3AF;
}

/* ---------- 商品卡（与首页同款，右栏窄所以尺寸略小） ---------- */
.grid {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
}
.pcard {
  width: 246rpx;
  background: #ffffff;
  border-radius: 16rpx;
  overflow: hidden;
  /* 列向 flex：同排等高时多余高度压到销量行上方（见 .p-meta 的 margin-top:auto） */
  display: flex;
  flex-direction: column;
  margin-bottom: 16rpx;
}
.p-cover-wrap {
  position: relative;
  width: 246rpx;
  height: 246rpx;
}
.p-cover {
  width: 246rpx;
  height: 246rpx;
  background: #EDF0EE;
}
/* 图区角标行（对齐 PC .badge-row / 首页同款）：flex 横排，放不下换行。
   分类页图区没有收藏心形，所以右边界不留位（卡片只有 246rpx，留位会挤掉一个角标） */
.p-badge-row {
  position: absolute;
  left: 10rpx;
  top: 10rpx;
  right: 10rpx;
  display: flex;
  flex-wrap: wrap;
  gap: 4rpx;
  pointer-events: none;
}
.p-badge {
  padding: 2rpx 8rpx;
  border-radius: 6rpx;
  font-size: 17rpx;
  font-weight: 600;
  color: #ffffff;
  line-height: 1.4;
  background: #C0392B;
  box-shadow: 0 1rpx 4rpx rgba(0, 0, 0, 0.18);
}
.p-badge-save { background: linear-gradient(180deg, #e0503c, #c0392b); }
.p-badge-hot { background: linear-gradient(180deg, #ff5a3c, #e23b1e); }
.p-badge-new { background: linear-gradient(180deg, #34b47a, #1f915f); }
.p-badge-vip { background: linear-gradient(180deg, #b9923f, #8a6b22); }
/* 活动标签：右下白底绿描边（与实心折扣角标区分，别被读成又一种优惠力度） */
.p-activity {
  position: absolute;
  right: 10rpx;
  bottom: 10rpx;
  max-width: calc(100% - 20rpx);
  padding: 2rpx 8rpx;
  background: rgba(255, 255, 255, 0.94);
  color: #0F6E56;
  border: 1rpx solid #0F6E56;
  border-radius: 6rpx;
  font-size: 15rpx;
  font-weight: 600;
  line-height: 1.5;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  box-shadow: 0 1rpx 4rpx rgba(0, 0, 0, 0.12);
}
.p-soldout {
  position: absolute;
  left: 0;
  top: 0;
  width: 246rpx;
  height: 246rpx;
  background: rgba(255, 255, 255, 0.72);
  display: flex;
  align-items: center;
  justify-content: center;
}
.p-soldout-t {
  width: 88rpx;
  height: 88rpx;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.9);
  color: #6B7280;
  font-size: 21rpx;
  text-align: center;
  line-height: 88rpx;
}
.p-body {
  flex: 1;
  display: flex;
  flex-direction: column;
  padding: 10rpx 12rpx 14rpx;
}
.p-name {
  display: block;
  font-size: 24rpx;
  color: #111827;
  line-height: 1.35;
  /* 原来固定 height: 64rpx（两行高度），单行商品名下面会空一整行 —— 改自适应 */
  max-height: 64rpx;
  overflow: hidden;
}
/* 价格行：实付价左、「＋」右（对齐 PC .price-line 布局关系）。
   分类页 246rpx 窄卡只放得下「价 + 按钮」，划线价与折标见下一行 */
.p-price-row {
  display: flex;
  align-items: center;
  margin-top: 6rpx;
}
.p-price {
  flex: 0 0 auto;
  font-size: 30rpx;
  color: #C0392B;
  font-weight: 600;
  line-height: 1.15;
}
.p-price-sub {
  display: flex;
  align-items: center;
  margin-top: 2rpx;
  max-width: 100%;
}
/* 会员价标签：文案由 memberLabel 决定（专属会员价→「会员价」/ 等级折扣→「金卡9.5折」） */
.p-vip {
  font-size: 19rpx;
  color: #0F6E56;
  background: #E1F5EE;
  border-radius: 6rpx;
  padding: 2rpx 6rpx;
  margin-left: 8rpx;
  line-height: 1.4;
}
.p-origin {
  font-size: 20rpx;
  color: #9CA3AF;
  text-decoration: line-through;
}
/* 信息行：已售 + 评分（替代原来的 .p-foot，加购按钮已上移到价格行） */
.p-meta {
  display: flex;
  align-items: center;
  /* 贴底：同排卡片等高时多出来的空间落在这里，而不是商品名下面 */
  margin-top: auto;
  padding-top: 8rpx;
  min-width: 0;
  overflow: hidden;
}
.p-sales {
  flex: 0 0 auto;
  font-size: 20rpx;
  color: #9CA3AF;
}
.p-rate {
  margin-left: 8rpx;
  font-size: 20rpx;
  color: #9A6A1C;
  flex: 0 0 auto;
  white-space: nowrap;
}
.p-rate-n {
  font-size: 18rpx;
  color: #B09468;
}
.p-add {
  flex: 0 0 auto;
  margin-left: auto;
  width: 46rpx;
  height: 46rpx;
  border-radius: 50%;
  background: #0F6E56;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: transform 0.18s cubic-bezier(0.34, 1.56, 0.64, 1), background 0.2s ease;
}
/* 点加号回弹（与首页一致） */
@keyframes p-add-pop {
  0% { transform: scale(1); }
  38% { transform: scale(0.78); }
  72% { transform: scale(1.16); }
  100% { transform: scale(1); }
}
.p-add-pop {
  animation: p-add-pop 0.46s cubic-bezier(0.34, 1.56, 0.64, 1);
}
.p-add-off {
  background: #E5E7EB;
}
.p-add-ico {
  color: #ffffff;
  font-size: 28rpx;
  line-height: 1;
}

.list-tip {
  text-align: center;
  font-size: 21rpx;
  color: #C4C0B6;
  padding: 18rpx 0 30rpx;
}
.list-empty {
  text-align: center;
  font-size: 24rpx;
  color: #9CA3AF;
  padding: 80rpx 0;
}

/* ---------- 加购后的底部轻提示条（与首页一致） ---------- */
.cart-tip {
  position: fixed;
  left: 24rpx;
  right: 24rpx;
  /* 分类页不是 tabBar 页，没有底部 tab 栏，贴底留 24rpx 即可 */
  bottom: calc(24rpx + env(safe-area-inset-bottom));
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 22rpx 26rpx;
  background: #0F6E56;
  border-radius: 18rpx;
  box-shadow: 0 10rpx 30rpx rgba(15, 110, 86, 0.3);
  transform: translateY(200rpx);
  opacity: 0;
  pointer-events: none;
  transition: transform 0.32s cubic-bezier(0.34, 1.2, 0.64, 1), opacity 0.24s ease;
  z-index: 900;
}
.cart-tip.show {
  transform: translateY(0);
  opacity: 1;
  pointer-events: auto;
}
.cart-tip-left {
  display: flex;
  align-items: center;
  gap: 12rpx;
}
.cart-tip-emoji {
  font-size: 30rpx;
  line-height: 1;
}
.cart-tip-text {
  color: #ffffff;
  font-size: 26rpx;
}
.cart-tip-count {
  color: #CDEADF;
  font-size: 24rpx;
}
.cart-tip-action {
  color: #ffffff;
  font-size: 26rpx;
  font-weight: 600;
  padding-left: 16rpx;
}
</style>
