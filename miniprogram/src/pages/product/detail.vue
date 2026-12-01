<template>
  <view class="detail" v-if="product">
    <!-- ===== 1. 主图轮播（多图可横滑 + 计数 + 点击看大图） ===== -->
    <view class="gallery">
      <swiper
        class="gallery-swiper"
        :current="currentImg"
        circular
        @change="onGalleryChange"
      >
        <swiper-item v-for="(u, i) in galleryImages" :key="i">
          <image class="gallery-img" :src="fullUrl(u)" mode="aspectFill" @click="previewGallery(i)" />
        </swiper-item>
      </swiper>
      <view class="gallery-counter" v-if="galleryImages.length > 1">{{ currentImg + 1 }}/{{ galleryImages.length }}</view>
      <view class="gallery-badges">
        <text class="g-badge hot" v-if="product.isHot === 1">热销</text>
        <text class="g-badge new" v-if="product.isNew === 1">新品</text>
        <text class="g-badge off" v-if="soldOut">已售罄</text>
      </view>
      <view class="fav" :class="{ on: faved }" @click="toggleFav">{{ faved ? '♥' : '♡' }}</view>
    </view>

    <!-- ===== 2. 价格卡 ===== -->
    <view class="card price-card">
      <!-- 秒杀标签：后端在秒杀生效时会把 price 换成秒杀价、originalPrice 换成原售价，
           这里标明来源，避免用户以为「价格突然变了」 -->
      <view class="flash-row" v-if="product.flashSaleId">
        <text class="flash-badge">限时秒杀</text>
        <text class="flash-tip" v-if="product.flashPerUserLimit > 0">每人限 {{ product.flashPerUserLimit }} 件</text>
        <text class="flash-tip" v-if="flashSale && flashSale.myBoughtQuantity > 0">你已买 {{ flashSale.myBoughtQuantity }} 件</text>
        <text class="flash-tip">秒杀商品不参与满减与优惠券</text>
      </view>
      <!-- 买满 / 抢完的说明：按钮已禁用，这里讲清为什么，别让用户以为是卡了 -->
      <view class="flash-block" v-if="flashBlockHint">{{ flashBlockHint }}</view>
      <view class="price-row">
        <text class="p-now"><text class="p-yen">¥</text>{{ effectivePrice }}</text>
        <text class="p-origin" v-if="showEffectiveOriginal">¥{{ effectiveOriginal }}</text>
        <!-- 「立省」必须与屏幕上这两个数字自洽：划线价 − 实付价。
             会员价生效时不显示 —— 下面会员行已经写了「已为你省 ¥X」，同一数字说两遍反而啰嗦 -->
        <text class="p-off" v-if="discountSave > 0 && !priceView">立省 ¥{{ discountSave }}</text>
      </view>
      <!-- 会员已生效：主价已是折后价，这里只说明来源。
           来源不同说法不同：专属会员价 → 「会员专享价」；等级折扣 → 「银卡9.8折」 -->
      <view class="member-row" v-if="priceView">
        <text class="m-badge">{{ priceView.source === 'member' ? '会员专享价' : (shortTier(priceView.levelName) + ' ' + memberRateText(priceView)) }}</text>
        <text class="m-price">已生效</text>
        <text class="m-tip">已为你省 ¥{{ memberSave }}</text>
      </view>
      <!-- 游客/普通用户：仍给升级引导（商品专属会员价） -->
      <view class="member-row" v-else-if="showMemberPrice">
        <text class="m-badge">会员价</text>
        <text class="m-price">¥{{ product.memberPrice }}</text>
        <text class="m-tip">升级会员再省 ¥{{ memberSave }}</text>
      </view>
      <view class="tag-row" v-if="tagList.length">
        <text class="p-tag" v-for="t in tagList" :key="t">{{ t }}</text>
      </view>
      <view class="stat-row">
        <text class="stat">已售 {{ product.sales || 0 }}</text>
        <!-- 精确库存不展示（2026-11-27 用户要求）：对买家没意义，还容易被比价/囤货的盯上。
             库存紧张时的紧迫感由下一行「仅剩 N 件」单独表达，只在低库存时才出现。 -->
        <text class="stat-warn" v-if="stockTight">仅剩 {{ product.stock }} 件，手慢无</text>
      </view>
    </view>

    <!-- ===== 3. 标题卡 ===== -->
    <view class="card title-card">
      <view class="p-name">{{ product.name }}</view>
      <view class="p-sub" v-if="product.subtitle">{{ product.subtitle }}</view>
      <view class="p-brand" v-if="product.brand">
        <text class="brand-label">品牌</text>
        <text class="brand-name">{{ product.brand }}</text>
      </view>
    </view>

    <!-- ===== 4. 规格选择（有 SKU 才出现） ===== -->
    <view class="card" v-if="hasSpec">
      <view class="sec-head">
        <text class="sec-title">选择规格</text>
        <text class="sec-hint" v-if="skuSpecText">{{ skuSpecText }}</text>
      </view>
      <view v-for="(vals, dim) in specDimensions" :key="dim" class="spec-row">
        <view class="spec-dim">{{ dim }}</view>
        <view class="spec-vals">
          <text
            v-for="v in vals"
            :key="v"
            class="spec-val"
            :class="{ active: selectedSpec[dim] === v }"
            @click="pickSpec(dim, v)"
          >{{ v }}</text>
        </view>
      </view>
    </view>

    <!-- ===== 5. 购买数量（所有商品都能选，不再依赖规格） ===== -->
    <view class="card qty-card">
      <view class="sec-head">
        <text class="sec-title">购买数量</text>
        <text class="sec-hint" v-if="stockTight">最多可买 {{ maxQty }} 件</text>
      </view>
      <view class="qty">
        <view class="q-btn" :class="{ off: quantity <= 1 }" @click="decQty">−</view>
        <text class="q-num">{{ quantity }}</text>
        <view class="q-btn" :class="{ off: quantity >= maxQty }" @click="incQty">+</view>
        <text class="q-total" v-if="totalAmount">小计 ¥{{ totalAmount }}</text>
      </view>
    </view>

    <!-- ===== 6. 服务与配送 ===== -->
    <view class="card service-card">
      <view class="sec-title">服务与配送</view>
      <view class="svc-row">
        <text class="svc-ico">⚡</text>
        <view class="svc-main">
          <text class="svc-strong">最快 30 分钟送达</text>
          <text class="svc-desc">门店自提随到随取 · 配送按所选时段送达</text>
        </view>
      </view>
      <view class="svc-row">
        <text class="svc-ico">🚚</text>
        <view class="svc-main">
          <text class="svc-strong">满 ¥99 免运费</text>
          <text class="svc-desc">未满收取 ¥8 配送费</text>
        </view>
      </view>
      <view class="svc-row">
        <text class="svc-ico">🛡</text>
        <view class="svc-main">
          <text class="svc-strong">坏果包赔 · 7 天无理由</text>
          <text class="svc-desc">收到有问题可在订单里申请售后</text>
        </view>
      </view>
    </view>

    <!-- ===== 7. 商品详情 ===== -->
    <view class="card" v-if="product.description">
      <view class="sec-title">商品详情</view>
      <view class="desc-text">{{ product.description }}</view>
      <view class="desc-meta">
        <text class="dm-item" v-if="product.brand">品牌：{{ product.brand }}</text>
        <text class="dm-item" v-if="unitText">规格单位：1{{ unitText }}</text>
        <text class="dm-item">商品编号：{{ product.sku }}</text>
      </view>
    </view>

    <!-- ===== 8. 商品评价 ===== -->
    <view class="card review-card">
      <view class="sec-head">
        <text class="sec-title">商品评价<text class="sec-count">（{{ reviewTotal }}）</text></text>
        <text class="sec-more" v-if="reviewTotal > reviews.length" @click="openAllReviews">
          查看全部 ›
        </text>
      </view>

      <!-- 评分汇总 -->
      <view class="rating-sum" v-if="ratingSummary">
        <view class="rs-left">
          <text class="rs-score">{{ ratingSummary.avgRating }}</text>
          <text class="rs-outof">分</text>
        </view>
        <view class="rs-right">
          <text class="rs-stars">{{ starString(ratingSummary.avgRating) }}</text>
          <text class="rs-count">{{ reviewTotal }} 位用户评价</text>
        </view>
      </view>

      <view v-if="reviews.length">
        <view v-for="r in reviews" :key="r.id" class="rv">
          <view class="rv-top">
            <text class="rv-avatar">{{ (r.nickname || '匿')[0] }}</text>
            <view class="rv-user">
              <text class="rv-name">{{ r.nickname || '匿名用户' }}</text>
              <text class="rv-stars">{{ starString(r.rating) }}</text>
            </view>
            <text class="rv-time">{{ formatTime(r.createdAt) }}</text>
          </view>
          <view class="rv-content">{{ r.content }}</view>
          <view class="rv-imgs" v-if="r.imageUrls && r.imageUrls.length">
            <image
              v-for="(u, i) in r.imageUrls"
              :key="i"
              class="rv-img"
              :src="fullUrl(u)"
              mode="aspectFill"
            />
          </view>
          <view class="rv-reply" v-if="r.replyContent">商家回复：{{ r.replyContent }}</view>
        </view>
      </view>
      <view v-else class="rv-empty">
        <text class="rv-empty-ico">📝</text>
        <text class="rv-empty-text">还没有人评价，买过的都在这——欢迎你来第一个分享</text>
      </view>
    </view>

    <!-- ===== 9. 猜你喜欢 ===== -->
    <view class="reco" v-if="recommends.length">
      <view class="reco-head">
        <text class="reco-line"></text>
        <text class="reco-title">猜你喜欢</text>
        <text class="reco-line"></text>
      </view>
      <view class="reco-grid">
        <view class="reco-card" v-for="p in recommends" :key="p.id" @click="openProduct(p)">
          <image class="reco-img" :src="fullUrl(p.coverUrl)" mode="aspectFill" />
          <view class="reco-body">
            <text class="reco-name">{{ p.name }}</text>
            <!-- 价格行：实付价 + 划线价 + 折标同排（对齐 PC .price-line）。
                 推荐卡没有加购按钮，宽度够放这三个 -->
            <view class="reco-price-row">
              <text class="reco-price">¥{{ (memberView(p) && memberView(p).price) || p.price }}</text>
              <text class="reco-origin" v-if="memberView(p)">¥{{ p.price }}</text>
              <text class="reco-origin" v-else-if="recoShowOrigin(p)">¥{{ p.originalPrice }}</text>
              <text class="reco-vip" v-if="memberView(p)">{{ memberLabel(memberView(p)) }}</text>
            </view>
            <!-- 信息行：人买过 + 评分（带条数），对齐 PC .meta-line -->
            <view class="reco-meta">
              <text class="reco-sales">{{ p.sales || 0 }} 人买过</text>
              <text class="reco-rate" v-if="ratingOf(p.id)"
                >★{{ ratingOf(p.id).text }}<text class="reco-rate-n">({{ ratingOf(p.id).count }})</text></text
              >
            </view>
          </view>
        </view>
      </view>
    </view>

    <view class="bottom-space"></view>

    <!-- ===== 10. 底部操作条 ===== -->
    <view class="bar">
      <view class="bar-side" @click="goCart">
        <text class="bar-ico">🛒</text>
        <text class="bar-txt">购物车</text>
      </view>
      <button class="bar-btn cart" :disabled="buyBlocked" @click="add">加入购物车</button>
      <button class="bar-btn buy" :disabled="buyBlocked" @click="buyNow">{{ buyBlockText }}</button>
    </view>
  </view>
</template>

<script setup>
import { ref, reactive, computed } from 'vue'
import { onLoad, onShow } from '@dcloudio/uni-app'
import { getProduct, listProducts } from '@/api/product'
import { listFlashSalesMine } from '@/api/flashSale'
import { listActiveActivities } from '@/api/activity'
import { productActivityTag } from '@/utils/activity'
import { addToCart } from '@/api/cart'
import { requireLogin } from '@/utils/authGuard'
import { syncCartBadge } from '@/utils/cartBadge'
import { listFavoriteIds, addFavorite, removeFavorite } from '@/api/favorite'
import { listProductReviews } from '@/api/review'
import { isLoggedIn } from '@/store/auth'
import { fullUrl } from '@/config'
import { starString, formatTime } from '@/utils/format'
import { ensureMemberProfile, memberView, memberRateText, memberLabel, shortTier } from '@/utils/memberPrice'
import { ensureRatings, ratingOf, ratingMap } from '@/utils/productRating'

const product = ref(null)
// 生效中的活动（商品角标用）
const activities = ref([])
const quantity = ref(1)
const selectedSpec = reactive({})
const faved = ref(false)
const reviews = ref([])
const reviewTotal = ref(0)
const ratingSummary = ref(null)
const recommends = ref([])
const currentImg = ref(0)

// 单位中文（与后台商品表单的 unit 取值对应；查不到就直接显示原值）
const UNIT_TEXT = {
  piece: '件', bag: '袋', kg: '千克', g: '克', bottle: '瓶',
  box: '盒', pack: '包', jin: '斤', portion: '份', ml: '毫升'
}
const unitText = computed(() => UNIT_TEXT[product.value?.unit] || '')

const soldOut = computed(() => (product.value?.stock || 0) <= 0)
const stockTight = computed(() => {
  const s = product.value?.stock || 0
  return s > 0 && s <= 20
})
// 数量上限：库存 与 秒杀剩余可买名额 取小（秒杀每场每人限购）
const maxQty = computed(() => {
  const stock = Math.max(1, product.value?.stock || 1)
  const left = myRemainingQuota.value
  return left != null && left > 0 ? Math.min(stock, left) : stock
})

// ===== 秒杀：我还能买几件 =====
// 商品详情接口只透出 flashSaleId / flashPrice / flashPerUserLimit，
// 「我已经买了几件、还剩几件」只有 /flash-sales 带登录态时才返回（myBoughtQuantity / myRemainingQuota）。
// 所以进页面后单独拉一次场次列表，按 productId 找到本场。
// ⚠️ 拉不到（未登录 / 接口挂了）时一律当「不限购」处理，绝不能误判成买满把按钮禁掉。
const flashSale = ref(null)
const myRemainingQuota = computed(() => {
  const s = flashSale.value
  if (!s || s.myRemainingQuota == null) return null
  return Number(s.myRemainingQuota)
})
// 每人限购已用尽（含未付款订单占用的名额）
const flashBoughtFull = computed(() => myRemainingQuota.value != null && myRemainingQuota.value <= 0)
// 整场名额抢完（与限购无关）
const flashQuotaGone = computed(() => {
  const s = flashSale.value
  return !!s && s.remainingQuota != null && Number(s.remainingQuota) <= 0
})
// 按钮是否禁用：库存售罄 / 我买满了 / 全场抢完
const buyBlocked = computed(() => soldOut.value || flashBoughtFull.value || flashQuotaGone.value)
const buyBlockText = computed(() => {
  if (flashBoughtFull.value) return '已买满'
  if (flashQuotaGone.value) return '已抢完'
  if (soldOut.value) return '已售罄'
  return '立即购买'
})
// 被拦的原因（底部按钮上方那行说明；普通售罄不显示，那是另一种事）
const flashBlockHint = computed(() => {
  if (!product.value?.flashSaleId) return ''
  if (flashBoughtFull.value) {
    const limit = Number(product.value.flashPerUserLimit || 0)
    const bought = Number((flashSale.value && flashSale.value.myBoughtQuantity) || 0)
    const n = bought > 0 ? bought : limit
    return limit > 0
      ? `该秒杀商品你已买满 ${n} 件（每人限购 ${limit} 件），已不可再购买`
      : '该秒杀商品你已达到限购上限，已不可再购买'
  }
  if (flashQuotaGone.value) return '这场秒杀的名额已经抢完了'
  return ''
})

async function loadFlashQuota() {
  if (!product.value || !product.value.flashSaleId) {
    flashSale.value = null
    return
  }
  try {
    const list = await listFlashSalesMine()
    // 与 PC / 商品卡同一口径：只认进行中（state === 'RUNNING'）的场次
    const hit = (list || []).find(
      (f) => Number(f.productId) === Number(product.value.id) && f.state === 'RUNNING'
    )
    flashSale.value = hit || null
    // 数量已经超过我能买的（比如上次留了 2，回来只剩 1）就压下来
    if (myRemainingQuota.value != null && quantity.value > maxQty.value) {
      quantity.value = maxQty.value
    }
  } catch (e) {
    flashSale.value = null   // 拿不到就按不限购处理，不误禁
  }
}

// —— 主图：优先多图（images），没有就用封面单图 ——
const galleryImages = computed(() => {
  const imgs = (product.value?.images || [])
    .slice()
    .sort((a, b) => (a.sortNo || 0) - (b.sortNo || 0))
    .map((it) => it.url)
    .filter(Boolean)
  if (imgs.length) return imgs
  return product.value?.coverUrl ? [product.value.coverUrl] : []
})

function onGalleryChange(e) {
  currentImg.value = e.detail.current
}

function previewGallery(i) {
  const urls = galleryImages.value.map((u) => fullUrl(u))
  if (!urls.length) return
  uni.previewImage({ current: urls[i] || urls[0], urls })
}

// —— 卖点标签（后端存的是逗号分隔字符串）——
const tagList = computed(() => {
  const raw = product.value?.tags || ''
  const tags = String(raw)
    .split(/[,，]/)
    .map((s) => s.trim())
    .filter(Boolean)
    .slice(0, 4)
  // 活动标签放最前（取「减免最大」的那条，与结算实付同一口径）；
  // 只对限定了分类/单品的活动显示，全场活动在首页横幅统一宣传
  const act = productActivityTag(activities.value, product.value)
  return act ? [act, ...tags].slice(0, 5) : tags
})

// —— 价格 ——
function safeParseSpec(str) {
  try {
    return JSON.parse(str || '{}') || {}
  } catch (e) {
    return {}
  }
}

const specDimensions = computed(() => {
  const skus = product.value?.skus || []
  const dims = {}
  for (const sku of skus) {
    const spec = safeParseSpec(sku.specJson)
    for (const key of Object.keys(spec)) {
      if (!dims[key]) dims[key] = []
      if (!dims[key].includes(spec[key])) dims[key].push(spec[key])
    }
  }
  return dims
})

const hasSpec = computed(() => Object.keys(specDimensions.value).length > 0)

const selectedSku = computed(() => {
  const skus = product.value?.skus || []
  if (!Object.keys(selectedSpec).length) return null
  return skus.find((sku) => {
    const spec = safeParseSpec(sku.specJson)
    return Object.keys(spec).every((k) => String(spec[k]) === String(selectedSpec[k]))
  }) || null
})

// 秒杀生效标记。后端在命中进行中的场次时会把 price 换成秒杀价、originalPrice 换成
// 「原售价」，并透出 flashSaleId / flashPrice。
// ⚠️ 秒杀商品**没有会员价这一说**（与 PC ProductPage 的 `!flashPrice &&` 同口径）：
// 价格只有两个 —— 秒杀价（主价）+ 原售价（划线）。秒杀价已经是最低价，再叠等级折扣
// 会出现「详情 13.62 / 购物车 13.90」两个价，用户一核对就是 bug（2026-11-30 反馈）。
const isFlash = computed(() => !!(product.value && product.value.flashSaleId))

const displayPrice = computed(() => {
  if (selectedSku.value && selectedSku.value.price != null) {
    const raw = Number(selectedSku.value.price)
    // 秒杀生效时规格价也要按折扣率套下来（与 PC 的 flashPrice、后端 FlashSale.flashPriceFor
    // 同一口径：规格价 × 秒杀价/基准价）。不套就会出现「选了规格价反而比秒杀价贵」。
    if (isFlash.value) {
      const base = Number(product.value.originalPrice || 0) // 后端把 originalPrice 设成了原售价
      const fp = Number(product.value.flashPrice || 0)
      if (base > 0 && fp > 0) return Math.round((raw * fp / base) * 100) / 100
    }
    return selectedSku.value.price
  }
  return product.value?.price
})
const displayOriginal = computed(() => {
  if (isFlash.value) {
    // 秒杀：划线价必须是「打折前的基准价」。走规格用规格原价，否则用后端给的原售价
    // （不能用商品自带的 originalPrice/吊牌价 —— 那是市场价，拿它划会让「省多少」虚高）
    if (selectedSku.value && selectedSku.value.price != null) return selectedSku.value.price
    return product.value?.originalPrice
  }
  if (selectedSku.value && selectedSku.value.originalPrice != null) return selectedSku.value.originalPrice
  return product.value?.originalPrice
})

// 「猜你喜欢」推荐卡的非会员划线价：吊牌价确实高于售价才划（与首页/分类页卡片同口径）。
// 必须写成函数 —— 小程序 wxml 不能调用 Number() 之类的 JS 方法。
function recoShowOrigin(p) {
  return p && p.originalPrice != null && Number(p.originalPrice) > Number(p.price || 0)
}
const showOriginal = computed(
  () => displayOriginal.value != null && Number(displayOriginal.value) > Number(displayPrice.value || 0)
)
// 会员实付价（与首页卡片 / PC 同口径）：基于当前 SKU 价取 min(专属会员价, 等级折扣)
// ⚠️ 秒杀生效时一律为 null —— 秒杀不叠会员价，主价直接就是秒杀价
const priceView = computed(() => (isFlash.value ? null : memberView(product.value, displayPrice.value)))
const effectivePrice = computed(() => (priceView.value ? priceView.value.price : displayPrice.value))
// 有会员折扣时划线价取「售价」，让「省了多少」跟实际下单口径一致；否则用原促销原价
const effectiveOriginal = computed(() => (priceView.value ? displayPrice.value : displayOriginal.value))
const showEffectiveOriginal = computed(() => {
  if (priceView.value) return true
  return showOriginal.value
})
// 「立省」= 屏幕上那条划线价 − 当前实付价，保证两个数字自洽。
// 旧写法用 displayOriginal - displayPrice（吊牌价 − 售价），会员登录后主价已换成会员价、
// 划线也换成售价，于是出现「划线 25.8 / 主价 23.9 / 立省 6.20」这种对不上的结果（用户报的 bug）。
const discountSave = computed(() => {
  if (!showEffectiveOriginal.value) return 0
  const saved = Number(effectiveOriginal.value) - Number(effectivePrice.value)
  return saved > 0 ? Math.round(saved * 100) / 100 : 0
})

// 会员价：只有真正低于当前售价才展示（给游客/普通用户的升级引导）
// 秒杀时不展示 —— 秒杀价已经比会员价低，挂「会员价 ¥X」只会让人以为还能更便宜
const showMemberPrice = computed(() => {
  if (isFlash.value) return false
  const m = Number(product.value?.memberPrice || 0)
  const p = Number(displayPrice.value || 0)
  return m > 0 && m < p
})
const memberSave = computed(() => {
  if (priceView.value) {
    return (Number(displayPrice.value) - Number(priceView.value.price)).toFixed(2)
  }
  if (!showMemberPrice.value) return '0.00'
  return (Number(displayPrice.value) - Number(product.value.memberPrice)).toFixed(2)
})

const totalAmount = computed(() => {
  const p = Number(displayPrice.value) || 0
  const t = Math.round(p * quantity.value * 100) / 100
  return t > 0 ? t : 0
})

const skuSpecText = computed(() =>
  Object.keys(selectedSpec)
    .sort()
    .map((k) => `${k}:${selectedSpec[k]}`)
    .join(' ')
)

function pickSpec(dim, val) {
  selectedSpec[dim] = val
}

function decQty() {
  if (quantity.value > 1) quantity.value -= 1
}
function incQty() {
  if (quantity.value < maxQty.value) quantity.value += 1
  else uni.showToast({ title: `最多可买 ${maxQty.value} 件`, icon: 'none' })
}

// —— 收藏 ——
async function loadFav() {
  if (!isLoggedIn()) return
  try {
    const ids = await listFavoriteIds()
    faved.value = Array.isArray(ids) && ids.includes(product.value.id)
  } catch (e) {
    /* 忽略 */
  }
}

async function toggleFav() {
  // 游客点收藏 → 弹「需要登录」，取消就留在原页继续看
  if (!requireLogin('收藏商品')) return
  try {
    if (faved.value) {
      await removeFavorite(product.value.id)
      faved.value = false
      uni.showToast({ title: '已取消收藏', icon: 'none' })
    } else {
      await addFavorite(product.value.id)
      faved.value = true
      uni.showToast({ title: '已收藏', icon: 'success' })
    }
  } catch (e) {
    uni.showToast({ title: (e && e.message) || '操作失败', icon: 'none' })
  }
}

// —— 评价：详情页只展示首屏 3 条，「查看全部」另开一页（2026-11-27 用户要求）——
// 原来是在这一页里每次追加 10 条：详情页越滑越长，还和「猜你喜欢」抢位置。
// ⚠️ page 必须从 **1** 开始：后端分页参数带 @Min(1)，传 0 会直接 400
// （"操作失败，请稍后重试"），异常被 catch 吞掉后 reviews 恒为空 ——
// 于是详情页 42 条评价一条都不显示，页面看着特别空（2026-11-08 修）。
const reviewSize = ref(3)

async function loadReviews(size = reviewSize.value) {
  try {
    const res = await listProductReviews(product.value.id, { page: 1, size })
    reviews.value = (res && res.items) ? res.items : []
    reviewTotal.value = (res && res.total) || reviews.value.length
    reviewSize.value = size
  } catch (e) {
    reviews.value = []
  }
}

/** 「查看全部」跳独立评价页；带上商品名做页面标题，省一次请求 */
function openAllReviews() {
  const id = product.value && product.value.id
  if (!id) return
  const name = encodeURIComponent((product.value && product.value.name) || '')
  uni.navigateTo({ url: '/pages/reviews/reviews?productId=' + id + '&name=' + name })
}

// —— 评分汇总：与商品卡共用同一份聚合缓存（utils/productRating），不重复打接口 ——
async function loadRatingSummary() {
  try {
    await ensureRatings()
    const hit = ratingMap.value[Number(product.value.id)]
    if (hit && Number(hit.count) > 0) {
      ratingSummary.value = {
        avgRating: Number(hit.avg || 0).toFixed(1),
        reviewCount: hit.count
      }
      // 列表接口的 total 与汇总同源（都排除 hidden），以较大的为准，避免显示 0 条却有评分
      if (!reviewTotal.value) reviewTotal.value = hit.count
    }
  } catch (e) {
    /* 汇总失败不影响主流程 */
  }
}

// —— 猜你喜欢：同分类其他商品（最多 6 个）——
async function loadRecommends() {
  try {
    const res = await listProducts({ categoryId: product.value.categoryId, page: 1, size: 8 })
    const items = (res && res.items) || []
    recommends.value = items
      .filter((it) => Number(it.id) !== Number(product.value.id))
      .slice(0, 6)
    // 同分类不够 6 个就退回全站热销补位
    if (recommends.value.length < 6) {
      const more = await listProducts({ page: 1, size: 12 })
      const exist = new Set(recommends.value.map((it) => Number(it.id)))
      exist.add(Number(product.value.id))
      for (const it of ((more && more.items) || [])) {
        if (recommends.value.length >= 6) break
        if (exist.has(Number(it.id))) continue
        recommends.value.push(it)
      }
    }
  } catch (e) {
    recommends.value = []
  }
}

function openProduct(p) {
  // 详情 → 详情用 redirectTo，避免页面栈越压越深
  uni.redirectTo({ url: '/pages/product/detail?id=' + p.id })
}

function goCart() {
  uni.switchTab({ url: '/pages/cart/cart' })
}

onLoad(async (opts) => {
  product.value = await getProduct(opts.id)
  const skus = product.value?.skus || []
  if (skus.length) {
    const first = safeParseSpec(skus[0].specJson)
    for (const k in first) selectedSpec[k] = first[k]
  }
  // 首屏关键内容先出（商品已渲染），下面这些并行拉、失败不影响主体
  ensureMemberProfile()   // 会员价：与首页共用同一份 profile，不重复请求
  loadFav()
  loadReviews()
  loadRatingSummary()
  loadRecommends()
  loadFlashQuota()        // 我在这场秒杀里还能买几件（决定按钮是否禁用）
  listActiveActivities()
    .then((list) => { activities.value = list || [] })
    .catch(() => { activities.value = [] })
})

// 从结算页 / 加购后回到详情页时名额会变（下单即占名额），重新拉一次；
// 这样「刚下单 2 件再返回」按钮立刻变成「已买满」，不用退出重进。
onShow(() => {
  if (product.value && product.value.flashSaleId) loadFlashQuota()
})

async function add() {
  if (!requireLogin('加入购物车')) return
  if (buyBlocked.value) {
    uni.showToast({ title: flashBlockHint.value || '这件已售罄', icon: 'none' })
    return
  }
  try {
    await addToCart(product.value.id, quantity.value, skuSpecText.value)
    // 详情页不是 tabBar 页，但角标要在用户切回 tab 页时是对的 —— 这里主动刷新一次
    syncCartBadge(true)
    uni.showToast({ title: '已加入购物车', icon: 'success' })
  } catch (e) {
    uni.showToast({ title: (e && e.message) || '加购失败，请重试', icon: 'none' })
  }
}

function buyNow() {
  if (!requireLogin('立即购买')) return
  if (buyBlocked.value) {
    uni.showToast({ title: flashBlockHint.value || '这件已售罄', icon: 'none' })
    return
  }
  const url =
    '/pages/checkout/checkout?mode=quick&productId=' + product.value.id +
    '&quantity=' + quantity.value +
    '&skuSpec=' + encodeURIComponent(skuSpecText.value)
  uni.navigateTo({ url })
}
</script>

<style scoped>
.detail {
  min-height: 100vh;
  background: #FAF8F3;
  padding-bottom: 24rpx;
}

/* ---------- 1. 主图 ---------- */
.gallery {
  position: relative;
}
.gallery-swiper {
  width: 100%;
  height: 660rpx;
  background: #f2efe8;
}
.gallery-img {
  width: 100%;
  height: 660rpx;
  background: #f2efe8;
}
.gallery-counter {
  position: absolute;
  right: 24rpx;
  bottom: 24rpx;
  padding: 6rpx 18rpx;
  border-radius: 24rpx;
  background: rgba(0, 0, 0, 0.45);
  color: #fff;
  font-size: 22rpx;
}
.gallery-badges {
  position: absolute;
  left: 24rpx;
  top: 24rpx;
  display: flex;
  gap: 10rpx;
}
.g-badge {
  padding: 4rpx 14rpx;
  border-radius: 8rpx;
  font-size: 20rpx;
  color: #fff;
}
.g-badge.hot { background: #C0392B; }
.g-badge.new { background: #0F6E56; }
.g-badge.off { background: #6B7280; }
.fav {
  position: absolute;
  top: 24rpx;
  right: 24rpx;
  width: 72rpx;
  height: 72rpx;
  line-height: 72rpx;
  text-align: center;
  border-radius: 50%;
  background: rgba(0, 0, 0, 0.4);
  color: #fff;
  font-size: 40rpx;
}
.fav.on {
  color: #C0392B;
  background: rgba(255, 255, 255, 0.92);
}

/* ---------- 卡片通用 ---------- */
.card {
  margin: 20rpx 24rpx 0;
  padding: 26rpx 24rpx;
  background: #fff;
  border-radius: 20rpx;
  box-shadow: 0 2rpx 12rpx rgba(15, 110, 86, 0.04);
}
.sec-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
}
.sec-title {
  font-size: 28rpx;
  font-weight: 600;
  color: #1F2937;
}
.sec-count {
  font-weight: 400;
  color: #9CA3AF;
  font-size: 24rpx;
}
.sec-hint {
  font-size: 22rpx;
  color: #9CA3AF;
}
.sec-more {
  font-size: 24rpx;
  color: #0F6E56;
}

/* ---------- 2. 价格 ---------- */
.price-card {
  margin-top: -28rpx;
  position: relative;
  z-index: 2;
}
/* 秒杀标识 */
.flash-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12rpx;
  margin-bottom: 12rpx;
}
.flash-badge {
  padding: 4rpx 14rpx;
  border-radius: 8rpx;
  background: linear-gradient(90deg, #FF6A3D 0%, #E8342B 100%);
  color: #fff;
  font-size: 21rpx;
  font-weight: 700;
}
.flash-tip {
  font-size: 21rpx;
  color: #B4746A;
}
/* 买满 / 抢完的说明：与 PC 详情页那条虚线框同语义（按钮已禁用，这里解释原因） */
.flash-block {
  margin-bottom: 12rpx;
  padding: 10rpx 14rpx;
  border-radius: 10rpx;
  background: #FFF6EC;
  border: 1rpx dashed #F0C4A8;
  color: #C0392B;
  font-size: 21rpx;
  line-height: 1.5;
}
.price-row {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
}
.p-now {
  color: #C0392B;
  font-size: 48rpx;
  font-weight: 700;
  line-height: 1;
}
.p-yen {
  font-size: 28rpx;
  font-weight: 600;
}
.p-origin {
  margin-left: 14rpx;
  color: #9CA3AF;
  font-size: 24rpx;
  text-decoration: line-through;
}
.p-off {
  margin-left: 14rpx;
  padding: 4rpx 12rpx;
  background: #FDECEA;
  color: #C0392B;
  font-size: 22rpx;
  border-radius: 8rpx;
}
.member-row {
  margin-top: 16rpx;
  display: flex;
  align-items: center;
  gap: 10rpx;
}
.m-badge {
  padding: 4rpx 12rpx;
  background: #0F6E56;
  color: #fff;
  font-size: 20rpx;
  border-radius: 6rpx;
}
.m-price {
  color: #0F6E56;
  font-size: 28rpx;
  font-weight: 600;
}
.m-tip {
  color: #9CA3AF;
  font-size: 22rpx;
}
.tag-row {
  margin-top: 16rpx;
  display: flex;
  flex-wrap: wrap;
  gap: 10rpx;
}
.p-tag {
  padding: 4rpx 14rpx;
  background: #F1F7F4;
  color: #0F6E56;
  font-size: 22rpx;
  border-radius: 8rpx;
}
.stat-row {
  margin-top: 16rpx;
  display: flex;
  align-items: center;
  gap: 24rpx;
}
.stat {
  color: #9CA3AF;
  font-size: 22rpx;
}
.stat-warn {
  color: #C0392B;
  font-size: 22rpx;
}

/* ---------- 3. 标题 ---------- */
.p-name {
  font-size: 34rpx;
  font-weight: 600;
  color: #1F2937;
  line-height: 1.4;
}
.p-sub {
  margin-top: 10rpx;
  font-size: 26rpx;
  color: #6B7280;
  line-height: 1.4;
}
.p-brand {
  margin-top: 16rpx;
  display: flex;
  align-items: center;
  gap: 12rpx;
}
.brand-label {
  font-size: 20rpx;
  color: #9CA3AF;
  padding: 2rpx 10rpx;
  border: 1rpx solid #E5E7EB;
  border-radius: 6rpx;
}
.brand-name {
  font-size: 24rpx;
  color: #4B5563;
}

/* ---------- 4. 规格 ---------- */
.spec-row {
  display: flex;
  align-items: flex-start;
  margin-top: 20rpx;
}
.spec-dim {
  width: 120rpx;
  flex-shrink: 0;
  color: #9CA3AF;
  font-size: 24rpx;
  line-height: 52rpx;
}
.spec-vals {
  flex: 1;
  display: flex;
  flex-wrap: wrap;
  gap: 14rpx;
}
.spec-val {
  padding: 0 24rpx;
  height: 52rpx;
  line-height: 52rpx;
  background: #FAF8F3;
  border: 1rpx solid #EDE9E1;
  border-radius: 10rpx;
  font-size: 24rpx;
  color: #4B5563;
}
.spec-val.active {
  background: #F1F7F4;
  border-color: #0F6E56;
  color: #0F6E56;
  font-weight: 600;
}

/* ---------- 5. 数量 ---------- */
.qty-card {
  display: flex;
  flex-direction: column;
  gap: 18rpx;
}
.qty {
  display: flex;
  align-items: center;
  gap: 0;
}
.q-btn {
  width: 64rpx;
  height: 56rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #FAF8F3;
  border: 1rpx solid #EDE9E1;
  font-size: 30rpx;
  color: #1F2937;
}
.q-btn:first-child {
  border-radius: 10rpx 0 0 10rpx;
}
.q-btn.off {
  color: #C9C4B8;
}
.q-num {
  min-width: 88rpx;
  height: 56rpx;
  line-height: 56rpx;
  text-align: center;
  border-top: 1rpx solid #EDE9E1;
  border-bottom: 1rpx solid #EDE9E1;
  font-size: 28rpx;
  background: #fff;
}
.q-btn:last-of-type {
  border-radius: 0 10rpx 10rpx 0;
}
.q-total {
  margin-left: 24rpx;
  color: #C0392B;
  font-size: 26rpx;
  font-weight: 600;
}

/* ---------- 6. 服务 ---------- */
.svc-row {
  display: flex;
  align-items: flex-start;
  gap: 16rpx;
  margin-top: 20rpx;
}
.svc-ico {
  font-size: 28rpx;
  line-height: 1.2;
}
.svc-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 4rpx;
}
.svc-strong {
  font-size: 26rpx;
  color: #1F2937;
}
.svc-desc {
  font-size: 22rpx;
  color: #9CA3AF;
}

/* ---------- 7. 详情 ---------- */
.desc-text {
  margin-top: 16rpx;
  font-size: 26rpx;
  color: #4B5563;
  line-height: 1.7;
}
.desc-meta {
  margin-top: 20rpx;
  padding-top: 18rpx;
  border-top: 1rpx dashed #EDE9E1;
  display: flex;
  flex-direction: column;
  gap: 8rpx;
}
.dm-item {
  font-size: 22rpx;
  color: #9CA3AF;
}

/* ---------- 8. 评价 ---------- */
.rating-sum {
  margin-top: 20rpx;
  padding: 20rpx;
  background: #FAF8F3;
  border-radius: 14rpx;
  display: flex;
  align-items: center;
  gap: 24rpx;
}
.rs-left {
  display: flex;
  align-items: baseline;
}
.rs-score {
  font-size: 52rpx;
  font-weight: 700;
  color: #0F6E56;
  line-height: 1;
}
.rs-outof {
  font-size: 22rpx;
  color: #9CA3AF;
  margin-left: 4rpx;
}
.rs-right {
  display: flex;
  flex-direction: column;
  gap: 6rpx;
}
.rs-stars {
  color: #F5A623;
  font-size: 26rpx;
  letter-spacing: 2rpx;
}
.rs-count {
  font-size: 22rpx;
  color: #9CA3AF;
}
.rv {
  padding: 22rpx 0;
  border-bottom: 1rpx solid #F5F2EC;
}
.rv:last-child {
  border-bottom: none;
  padding-bottom: 0;
}
.rv-top {
  display: flex;
  align-items: center;
  gap: 12rpx;
}
.rv-avatar {
  width: 52rpx;
  height: 52rpx;
  line-height: 52rpx;
  text-align: center;
  border-radius: 50%;
  background: #E8F3EE;
  color: #0F6E56;
  font-size: 24rpx;
  font-weight: 600;
}
.rv-user {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 12rpx;
}
.rv-name {
  font-size: 24rpx;
  color: #4B5563;
}
.rv-stars {
  color: #F5A623;
  font-size: 22rpx;
}
.rv-time {
  font-size: 20rpx;
  color: #C4C0B6;
}
.rv-content {
  margin-top: 12rpx;
  font-size: 26rpx;
  color: #1F2937;
  line-height: 1.6;
}
.rv-imgs {
  margin-top: 12rpx;
  display: flex;
  gap: 10rpx;
}
.rv-img {
  width: 140rpx;
  height: 140rpx;
  border-radius: 10rpx;
  background: #f2efe8;
}
.rv-reply {
  margin-top: 12rpx;
  padding: 12rpx 16rpx;
  background: #F7F5F0;
  border-radius: 10rpx;
  font-size: 22rpx;
  color: #6B7280;
}
.rv-empty {
  padding: 40rpx 0 20rpx;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12rpx;
}
.rv-empty-ico {
  font-size: 44rpx;
}
.rv-empty-text {
  font-size: 22rpx;
  color: #9CA3AF;
  text-align: center;
  padding: 0 40rpx;
  line-height: 1.6;
}

/* ---------- 9. 猜你喜欢 ---------- */
.reco {
  margin: 28rpx 24rpx 0;
}
.reco-head {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 16rpx;
  margin-bottom: 20rpx;
}
.reco-line {
  width: 60rpx;
  height: 1rpx;
  background: #E5E1D8;
}
.reco-title {
  font-size: 26rpx;
  font-weight: 600;
  color: #4B5563;
}
.reco-grid {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
}
.reco-card {
  width: 330rpx;
  margin-bottom: 20rpx;
  background: #fff;
  border-radius: 18rpx;
  overflow: hidden;
  box-shadow: 0 2rpx 12rpx rgba(15, 110, 86, 0.04);
}
.reco-img {
  width: 330rpx;
  height: 240rpx;
  background: #f2efe8;
}
.reco-body {
  padding: 14rpx 16rpx 18rpx;
}
.reco-name {
  font-size: 24rpx;
  color: #1F2937;
  line-height: 1.35;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  height: 66rpx;
}
/* 价格行：实付价 + 划线价 + 折标同排（对齐 PC .price-line；推荐卡没有加购按钮，宽度够） */
.reco-price-row {
  margin-top: 10rpx;
  display: flex;
  align-items: baseline;
  flex-wrap: nowrap;
  overflow: hidden;
}
.reco-price {
  flex: 0 0 auto;
  margin-right: 8rpx;
  color: #C0392B;
  font-size: 28rpx;
  font-weight: 700;
  line-height: 1.15;
}
.reco-origin {
  flex: 0 1 auto;
  min-width: 0;
  margin-right: 8rpx;
  font-size: 18rpx;
  color: #9CA3AF;
  text-decoration: line-through;
  white-space: nowrap;
  overflow: hidden;
}
.reco-vip {
  flex: 0 0 auto;
  font-size: 17rpx;
  color: #0F6E56;
  background: #E1F5EE;
  border-radius: 6rpx;
  padding: 1rpx 6rpx;
  white-space: nowrap;
}
/* 信息行：人买过 + 评分（对齐 PC .meta-line，替代原来右下角竖排） */
.reco-meta {
  display: flex;
  align-items: center;
  margin-top: 8rpx;
  min-width: 0;
  overflow: hidden;
}
.reco-sales {
  font-size: 20rpx;
  color: #9CA3AF;
  flex: 0 0 auto;
}
.reco-rate {
  margin-left: 10rpx;
  font-size: 20rpx;
  color: #9A6A1C;
  flex: 0 0 auto;
  white-space: nowrap;
}
.reco-rate-n {
  font-size: 18rpx;
  color: #B09468;
}

/* ---------- 10. 底部操作条 ---------- */
.bottom-space {
  height: 140rpx;
}
.bar {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  display: flex;
  align-items: center;
  gap: 16rpx;
  padding: 16rpx 24rpx calc(16rpx + env(safe-area-inset-bottom));
  background: #fff;
  box-shadow: 0 -4rpx 20rpx rgba(0, 0, 0, 0.06);
  z-index: 100;
}
.bar-side {
  width: 96rpx;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2rpx;
}
.bar-ico {
  font-size: 32rpx;
  line-height: 1.1;
}
.bar-txt {
  font-size: 18rpx;
  color: #9CA3AF;
}
.bar-btn {
  flex: 1;
  height: 84rpx;
  line-height: 84rpx;
  text-align: center;
  border-radius: 42rpx;
  font-size: 28rpx;
  font-weight: 600;
  padding: 0;
  margin: 0;
}
.bar-btn.cart {
  background: #F1F7F4;
  color: #0F6E56;
  border: 1rpx solid #0F6E56;
}
.bar-btn.buy {
  background: #0F6E56;
  color: #fff;
}
.bar-btn[disabled] {
  background: #D8D4CA;
  color: #fff;
  border-color: #D8D4CA;
}
</style>
