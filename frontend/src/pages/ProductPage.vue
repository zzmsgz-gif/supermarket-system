<template>
<section class="data-panel product-detail" v-reveal>
        <div class="detail-nav">
          <button class="ghost" @click="backFromProduct">返回商品列表</button>
          <span class="detail-crumb">商品列表 / {{ categoryName(productDetail.data?.categoryId) }} / {{ productDetail.data?.name || '' }}</span>
        </div>

        <div v-if="productDetail.loading" class="pd-skeleton" aria-hidden="true">
          <div class="pd-sk-gallery sk-shimmer"></div>
          <div class="pd-sk-info">
            <skeleton-lines :lines="6" :title="true" />
          </div>
        </div>
        <div v-else-if="!productDetail.data" class="empty">商品信息加载失败，请稍后重试</div>

        <template v-else>
          <div class="detail-grid">
            <div class="detail-gallery">
              <div class="detail-image">
                <img v-if="currentGalleryImage" :src="currentGalleryImage" :alt="productDetail.data.name" @error="imgFallback($event, productDetail.data.name)" />
                <span v-else class="detail-fallback">{{ initials(productDetail.data.name) }}</span>
                <span v-if="productDetail.data.isHot" class="corner-badge hot">热</span>
                <span v-if="productDetail.data.isNew" class="corner-badge new">新</span>
              </div>
              <div class="gallery-thumbs" v-if="galleryImages.length > 1">
                <button
                  v-for="(img, i) in galleryImages"
                  :key="i"
                  type="button"
                  class="thumb"
                  :class="{ active: i === currentImageIndex }"
                  @click="currentImageIndex = i"
                >
                  <img :src="img" alt="商品图" @error="imgFallback($event, productDetail.data.name)"  loading="lazy" decoding="async"/>
                </button>
              </div>
              <div class="gallery-note">商品编号 {{ productDetail.data.sku }}</div>
            </div>

            <div class="detail-info">
              <div class="detail-tags">
                <span class="tag">{{ categoryName(productDetail.data.categoryId) }}</span>
                <span :class="['tag', productDetail.data.status === 'ON_SALE' ? 'ok' : 'muted']">{{ formatProductStatus(productDetail.data.status) }}</span>
                <span v-if="Number(productDetail.data.stock) <= 0" class="tag warn">已售罄</span>
              </div>
              <h2>{{ productDetail.data.name }}</h2>
              <p class="detail-subtitle">{{ productDetail.data.subtitle || '暂无副标题' }}</p>

              <div class="detail-price">
                <strong>{{ money(flashPrice || detailPrice) }}</strong>
                <template v-if="flashPrice">
                  <span class="detail-origin">原价 {{ money(flashOrigin) }}</span>
                  <span class="detail-flash">限时秒杀 · {{ flashDeadlineText(flashSale) }}<template v-if="Number(flashSale.perUserLimit) > 0"> · 每人限购 {{ flashSale.perUserLimit }} 件</template><template v-if="flashSale.remainingQuota != null && flashSale.remainingQuota <= 10"> · 仅剩 {{ flashSale.remainingQuota }} 件</template></span>
                  <!-- 「省¥X」胶囊已按 2026-10-13 用户要求从详情页移除；秒杀让利只在
                       购物车/结算行以「省 ¥X」表达（基准=实际售价−秒杀应付价，见 CartItemResponse）。 -->
                </template>
              <template v-else>
                <template v-if="memberView">
                  <span class="detail-sale">普通价 {{ money(memberView.original) }}</span>
                </template>
                <template v-else>
                  <span v-if="detailOrigin > 0" class="detail-origin">原价 {{ money(detailOrigin) }}</span>
                  <!-- 「省¥X」= 售价 − 实付，不是吊牌价 − 实付（2026-10-12 用户反馈，与 10-06 金额口径同病灶）：
                       吊牌价是运营参考价，拿它算"省多少"会把虚高部分也算成让利，结算页一核对就对不上。
                       非会员实付=售价 → 本胶囊自动不显示；会员让利按 10-06 口径由「普通价」对照+等级标签表达，不列已省。 -->
                  <span v-if="saveVsSale >= 1" class="detail-discount">省 {{ money(saveVsSale) }} · 约 {{ discountRate(salePrice, detailPrice) }} 折</span>
                </template>
              </template>
              <!-- 会员折扣标签：秒杀价生效时一律不显示（2026-10-12 用户反馈「秒杀商品还挂金卡x.x折」）。
                   秒杀价已是最低价、不再叠等级折扣，挂上去用户会以为还能更便宜 → 与 ProductCard 同口径。 -->
              <span v-if="!flashPrice && memberView && memberView.source === 'member'" class="detail-member">会员价 {{ money(memberView.price) }}</span>
              <span v-else-if="!flashPrice && memberView && memberView.source === 'tier'" class="detail-member">{{ memberView.name }} {{ (memberView.rate * 10).toFixed(1) }}折</span>
              <span v-else-if="!flashPrice && memberPrice" class="detail-member">会员专享价 {{ money(memberPrice) }}</span>
                <span v-if="selectedSkuPrice" class="detail-spec-price">已选规格价</span>
                <span class="detail-unit">/ {{ formatUnit(productDetail.data.unit) }}</span>
              </div>

              <!-- 营销 / 卖点标签：活动标签在最前（只对限定了分类、单品的活动显示），
                   后面跟商品 tags。与小程序 detail.vue 的 tag-row 完全同口径
                   （2026-11-25 用户要求 PC 补上，此前只有小程序有）。 -->
              <div class="detail-taglist" v-if="detailTagList.length">
                <span v-for="t in detailTagList" :key="t" class="detail-tag">{{ t }}</span>
              </div>

              <p v-if="flashPrice" class="flash-excl-hint">⚡ 秒杀商品为独立优惠，不参与全场满减、活动与优惠券</p>
              <dl class="detail-meta">
                <!-- 2026-10-07 去掉「剩余库存」：对普通商品是废话（能买就说明有货），
                     对秒杀品又会与真实名额脱节（product.stock 与 flash_sale 名额两条独立
                     加减路径，实测 159 差 2、162 差 5），显示一个不准的数字比不显示更糟。
                     买不了时页面下方直接给「已售罄」提示，信息量足够。
                     「累计销量」保留 —— 它是销量榜与热销排序的依据，对用户有参考意义。 -->
                <!-- 累计销量：秒杀品必须用 flash_sale.soldQuota，不能用 product.sales。
                     两者是**两条独立加减路径**：下单走 flash_sale.reserveQuota 加 soldQuota，
                     product.sales 只在 deductStock/returnStock 里动 —— 秒杀品建商品时 sales 置 0，
                     此后基本没人再改它。于是卖出去一件也仍显示 0（2026-10-07 用户实测发现，
                     牛奶秒杀 1 件、销量 0）。对普通商品 sales 才是对的，所以按是否秒杀分流。 -->
                <div>
                  <!-- soldQuota 来自秒杀列表；直接进详情页时列表没加载（走的详情兜底），
                       这时退回商品累计销量，不要凭空显示「已抢 0 件」 -->
                  <dt>{{ (flashSale && flashSale.soldQuota != null) ? '已抢' : '累计销量' }}</dt>
                  <dd>{{ (flashSale && flashSale.soldQuota != null) ? flashSale.soldQuota : (productDetail.data.sales ?? 0) }} {{ formatUnit(productDetail.data.unit) }}</dd>
                </div>
                <div><dt>所属分类</dt><dd>{{ categoryName(productDetail.data.categoryId) }}</dd></div>
                <div><dt>商品编号</dt><dd>{{ productDetail.data.sku }}</dd></div>
              </dl>

              <p class="detail-brand" v-if="productDetail.data.brand">品牌：{{ productDetail.data.brand }}</p>

              <div class="spec-area" v-if="Object.keys(specDimensions).length">
                <div class="spec-dim" v-for="(values, dim) in specDimensions" :key="dim">
                  <span class="spec-label">{{ dim }}</span>
                  <div class="spec-options">
                    <button
                      v-for="val in values"
                      :key="val"
                      type="button"
                      class="spec-opt"
                      :class="{ active: selectedSpec[dim] === val }"
                      @click="selectedSpec[dim] = val"
                    >{{ val }}</button>
                  </div>
                </div>
                <p class="spec-selected" v-if="selectedSpecText">已选：{{ selectedSpecText }}</p>
              </div>

              <div v-if="isAdmin" class="admin-note">管理员仅查看商品信息，不能下单</div>
              <div v-else-if="Number(productDetail.data.stock) <= 0" class="admin-note">该商品已售罄，暂时无法购买</div>
              <div v-else class="detail-buy">
                <div class="qty-picker">
                  <button type="button" :disabled="flashCapped" @click="changeDetailQty(-1)">−</button>
                  <span>{{ detailQuantity }}</span>
                  <button type="button" :disabled="flashCapped || qtyOverQuota" @click="changeDetailQty(1)">+</button>
                </div>
                <!-- 秒杀名额不够当前选购件数时也要禁用：让用户当场看到「买不了」，
                     而不是点下去被后端 409 拦。
                     title 要在「已买满」时也给原因 —— 否则禁用按钮是纯灰的，用户不知道该做什么
                     （下方横幅只在 flashCapped 时出现，qtyOverQuota 的场景没有横幅）。
                2026-10-07 用户实测返工：disabled 属性生效了（点击无反应），但 .detail-buy
                     的按钮**没有 :disabled 样式**，看起来完全正常 —— 用户不知道被禁用了，
                     只觉得「点了没反应、页面坏了」。所以：① 文案直接换状态（下方两个
                     computed）；② styles.css 补 .detail-buy button:disabled 灰化。 -->
                <button class="js-add-cart" :disabled="flashCapped || qtyOverQuota" :title="buyDisabledTitle" @click="addDetailToCart">{{ addCartLabel }}</button>
                <button class="ghost" :disabled="flashCapped || qtyOverQuota" :title="buyDisabledTitle" @click="buyDetailNow">{{ buyNowLabel }}</button>
                <button class="ghost fav-detail-btn" :class="{ on: favorited }" @click="toggleFavorite(productDetail.data)">
                  <svg viewBox="0 0 24 24" :fill="favorited ? 'currentColor' : 'none'" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 21s-7-4.9-7-10.2A4.3 4.3 0 0 1 12 7.9 4.3 4.3 0 0 1 19 10.8C19 16.1 12 21 12 21z"/></svg>
                  {{ favorited ? '已收藏' : '收藏' }}
                </button>
              </div>
              <small v-if="qtyOverQuota && !flashCapped" class="quota-short-tip">{{ flashQuotaShortMsg }}</small>
              <div v-if="flashCapped" class="flash-capped-buy">
                <p>{{ flashCappedReason }}</p>
                <button v-if="flashSale.sourceProductId" class="link-btn" type="button" @click="openOriginalProduct">查看原商品 · 按原价购买</button>
              </div>
            </div>
          </div>

          <div class="detail-section">
            <h3>商品描述</h3>
            <p class="detail-desc">{{ productDetail.data.description || '暂无商品描述' }}</p>
          </div>

          <div class="detail-section" v-if="productDetail.data.attributes && productDetail.data.attributes.length">
            <h3>商品参数</h3>
            <table class="param-table">
              <tbody>
                <tr v-for="attr in productDetail.data.attributes" :key="attr.id || attr.attrName">
                  <th>{{ attr.attrName }}</th>
                  <td>{{ attr.attrValue }}</td>
                </tr>
              </tbody>
            </table>
          </div>

          <div class="detail-section" v-if="relatedProducts.length" v-reveal>
            <h3>相关推荐</h3>
              <div class="related-grid" v-reveal.stagger>
                <ProductCard v-for="p in relatedProducts" :key="p.id" :product="p" mode="compact" @open="openProductDetail" />
              </div>
          </div>

          <div class="detail-section">
            <div class="panel-head">
              <h3>用户评价（{{ productDetail.reviewsTotal }}）</h3>
              <span v-if="detailRating" class="rating-overall">
                平均 <StarRating :rating="detailRating.avg" /> <b>{{ detailRating.avg.toFixed(1) }}</b> 分 · 共 {{ detailRating.count }} 条
              </span>
            </div>
            <div v-if="!productDetail.reviews.length" class="empty">暂无评价，购买并确认收货后即可评价</div>
            <div v-else class="review-list">
              <div v-for="review in productDetail.reviews" :key="review.id" class="review-item">
                <div class="review-head">
                  <!-- 评价者头像（2026-10-07 用户要求）。没有头像时用昵称首字占位，
                       不留空白 —— 空白头像会被误读成「加载失败」。 -->
                  <!-- 有头像时可点开看大图（与评价晒图同一套预览器）；无头像只有首字占位，没东西可放大就不挂点击 -->
                  <span class="review-avatar" :class="{ 'is-clickable': review.avatarUrl }"
                        :title="review.avatarUrl ? '点击看大图' : ''"
                        @click="review.avatarUrl && openImageViewer(review.avatarUrl)">
                    <img v-if="review.avatarUrl" :src="review.avatarUrl" :alt="review.nickname || '用户'" loading="lazy" />
                    <template v-else>{{ initials(review.nickname || '匿') }}</template>
                  </span>
                  <span class="review-user">{{ review.nickname || '匿名用户' }}</span>
                  <StarRating :rating="review.rating" />
                  <span class="review-date">{{ formatDate(review.createdAt) }}</span>
                </div>
                <p>{{ review.content || '默认好评' }}</p>
                <!-- 晒图可点开看大图：一次传整个列表才能左右切换（2026-10-07 用户要求） -->
                <div v-if="review.imageUrls && review.imageUrls.length" class="review-imgs">
                  <img v-for="(img, idx) in review.imageUrls" :key="idx" :src="img" alt="评价图片"
                       @error="imgFallback($event, '晒图')" loading="lazy" decoding="async"
                       @click="openImageViewer(img, { all: review.imageUrls, index: idx })" />
                </div>
                <!-- 商家回复：后台回完必须在这里露出来，否则"回复"这个动作等于白做 -->
                <div v-if="review.replyContent" class="review-reply">
                  <span class="review-reply-tag">商家回复</span>
                  <span class="review-reply-text">{{ review.replyContent }}</span>
                  <small v-if="review.replyAt" class="review-reply-date">{{ formatDate(review.replyAt) }}</small>
                </div>
              </div>
              <!-- 评价分页（#541，2026-10-14 换数字页码）：复用全站 Pager，仅 >1 页渲染；
                   总条数在上方「用户评价（N）」标题常驻可见 -->
              <Pager
                :page="productDetail.reviewsPage"
                :total="productDetail.reviewsTotal"
                :size="productDetail.reviewsSize"
                :loading="productDetail.reviewsLoading"
                @go="p => loadReviewsPage(p)"
              />
            </div>
          </div>
        </template>
      </section>
</template>

<script>
import { inject } from 'vue';
import { computed, watch } from 'vue';
export default {
  name: 'ProductPage',
  setup() {
    const appCtx = inject('appCtx');
    // 当前商品的平均星级（ratingSummaryMap 无该商品时为 null，即暂无评价）
    const detailRating = computed(() => (appCtx.ratingSummaryMap.value || {})[appCtx.productDetail.data.id] || null);
    // 营销 / 卖点标签（活动在最前 + 商品 tags，最多 5 个）。
    // 口径与小程序 detail.vue 的 tagList 完全一致：活动只算限定了分类/单品的（全场活动由页头公告宣传），
    // 后端 tags 是逗号分隔字符串（如「中秋,月饼,蛋黄」）。
    const detailTagList = computed(() => {
      const data = appCtx.productDetail.data;
      if (!data) return [];
      const tags = String(data.tags || '')
        .split(/[,，]/)
        .map((s) => s.trim())
        .filter(Boolean)
        .slice(0, 4);
      const act = typeof appCtx.productActivityTag === 'function' ? appCtx.productActivityTag(data) : '';
      return act ? [act, ...tags].slice(0, 5) : tags;
    });
    // 限时秒杀：优先用 appCtx 已加载的秒杀列表（有 soldQuota / remainingQuota 等展示字段），
    // **列表为空时用详情接口透出的秒杀元信息兜底**。
    // ⚠️ 这个兜底是必须的：flashSales 靠首页/秒杀页加载，直接打开或刷新详情页时它是空的，
    // 之前就会一路掉进会员价分支 —— 秒杀价再打 9.8 折、划线价变成秒杀价本身（2026-11-30 反馈）。
    const flashSale = computed(() => {
      const d = appCtx.productDetail.data;
      const list = (appCtx.flashSales && appCtx.flashSales.value) || [];
      const fromList = list.find((f) => Number(f.productId) === Number(d?.id) && f.state === 'RUNNING');
      if (fromList) return fromList;
      if (d && d.flashSaleId) {
        return {
          id: d.flashSaleId,
          productId: d.id,
          flashPrice: Number(d.flashPrice || 0),
          // 基准价（原售价）：与 /flash-sales 列表的 price 同义，供 flashBasePrice 统一取用
          basePrice: Number(d.originalPrice || 0),
          endTime: d.flashEndTime,
          perUserLimit: Number(d.flashPerUserLimit || 0),
          // 详情接口不带名额/销量，留 null（模板里都按 != null 判断，不会显示假数据）
          remainingQuota: null,
          myRemainingQuota: null,
          soldQuota: null,
          sourceProductId: null,
          state: 'RUNNING',
          fromDetail: true,
        };
      }
      return null;
    });
    // 这件秒杀品此刻是否已经完全买不了。两种「买不到」都要拦住，否则用户点下去才被后端 409 拦：
    //   ① 我买满了 —— myRemainingQuota === 0（每人限购已用尽，含未付款订单占用的名额）
    //   ② 全场抢完了 —— remainingQuota <= 0（总名额售罄，跟限购无关）
    // 注意 myRemainingQuota 为 null 表示「本场不限购」，此时不能当成买满。
    const flashCapped = computed(() => {
      const f = flashSale.value;
      if (!f) return false;
      const myLeft = f.myRemainingQuota;
      const myBoughtOut = myLeft !== null && myLeft !== undefined && Number(myLeft) <= 0;
      const allSoldOut = f.remainingQuota !== null && f.remainingQuota !== undefined && Number(f.remainingQuota) <= 0;
      return myBoughtOut || allSoldOut;
    });
    // 禁用原因文案：区分「我买满了」与「全场抢完了」，前者给去原商品的入口，后者只能等下一场。
    const flashCappedReason = computed(() => {
      const f = flashSale.value;
      if (!f || !flashCapped.value) return '';
      const myLeft = f.myRemainingQuota;
      if (myLeft !== null && myLeft !== undefined && Number(myLeft) <= 0) {
        return `该秒杀商品你已买满 ${f.perUserLimit} 件（每人限购），已不可再购买。`;
      }
      return '该场秒杀名额已抢完，本场已结束，如需购买请关注下一场。';
    });
    // 禁用原因文案：买满时给 buyDisabledTitle 的内容，数量超限时给「请把数量调到 N 件」。
    // 两种都要有 —— 禁用的灰按钮不解释原因，用户只会以为页面坏了。
    const buyDisabledTitle = computed(() => {
      if (flashCapped.value) return flashCappedReason.value;
      if (qtyOverQuota.value) return flashQuotaShortMsg.value;
      return '';
    });

    // 禁用时的按钮文案：把状态直接写在按钮上，不依赖悬停 title 或下方横幅。
    // ⚠️ disabled 只是让点击失效，**不提供任何视觉/文字信息** ——
    // 2026-10-07 用户实测：「秒杀商品按钮还是能点击啊，只是点完后没反应罢了」，
    // 根因不是禁用失效，而是按钮看起来完全正常（缺 :disabled 样式 + 文案不变）。
    // 正常态两个按钮各回各的原文案；禁用态共用同一个状态词（两个动作都做不了）。
    const buyBtnState = computed(() => {
      if (!flashCapped.value && !qtyOverQuota.value) return '';
      const f = flashSale.value;
      if (flashCapped.value) {
        const myLeft = f?.myRemainingQuota;
        if (myLeft !== null && myLeft !== undefined && Number(myLeft) <= 0) return '已买满';
        return '已抢完';
      }
      return '名额不足';
    });
    const addCartLabel = computed(() => buyBtnState.value || '加入购物车');
    const buyNowLabel = computed(() => buyBtnState.value || '立即购买');

    // 「我还能买几件」：优先按每人限购的剩余额度取下限，再与全场剩余名额取更小者。
    // 两个维度任一为 0 都意味着这件秒杀品当前买不了。返回 null 表示不限购（无上限概念）。
    const flashMyLeft = computed(() => {
      const f = flashSale.value;
      if (!f) return null;
      const l = f.myRemainingQuota;
      if (l === null || l === undefined) return null; // 本场不限购
      return Number(l);
    });
    const flashAllLeft = computed(() => {
      const f = flashSale.value;
      if (!f) return null;
      const r = f.remainingQuota;
      return (r === null || r === undefined) ? null : Number(r);
    });
    // 当前选购件数已超出还能买的件数（还没到 0，但比如只剩 1 件却选了 3 件）
    //
    // ⚠️ `left <= 0`（已售罄）**必须排除**（2026-10-10 修）：
    // 售罄时 1 > 0 成立 → 进「超出配额」分支 → 页面显示
    // 「本场只剩 0 件，请先把数量调到 0 件」—— 荒谬（商品早卖完，调到 0 也买不了）。
    // 售罄由 flashCapped 分支单独展示（带「查看原商品」入口），这里不该再插一脚。
    const qtyOverQuota = computed(() => {
      if (flashCapped.value) return false;
      const caps = [flashMyLeft.value, flashAllLeft.value, Number(appCtx.productDetail.data?.stock || 0)]
        .filter((v) => v !== null && !Number.isNaN(v));
      if (!caps.length) return false;
      const left = Math.min(...caps);
      if (left <= 0) return false;   // 已售罄：不提示「调数量」，改数量无意义
      return Number(appCtx.detailQuantity?.value || 1) > left;
    });
    const flashQuotaShortMsg = computed(() => {
      const caps = [flashMyLeft.value, flashAllLeft.value, Number(appCtx.productDetail.data?.stock || 0)]
        .filter((v) => v !== null && !Number.isNaN(v));
      const left = caps.length ? Math.min(...caps) : 0;
      const f = flashSale.value;
      const who = flashMyLeft.value !== null && flashMyLeft.value <= (flashAllLeft.value ?? Infinity)
        ? `「${f?.name || '该秒杀商品'}」每人限购 ${f?.perUserLimit} 件，你还能买 ${left} 件`
        : `「${f?.name || '该秒杀商品'}」本场只剩 ${left} 件`;
      return `${who}，请先把数量调到 ${left} 件`;
    });
    function openOriginalProduct() {
      const srcId = flashSale.value && flashSale.value.sourceProductId;
      if (srcId && typeof appCtx.openProductDetail === 'function') appCtx.openProductDetail({ id: srcId });
    }
    // 秒杀价的「基准价」= 打折前的原售价，用于折算出规格价上的秒杀价、也用于划线价。
    // 三个来源按优先级：规格价（走规格时）/ 场次对象自带的基准 / 详情的 originalPrice。
    // 场次的基准价字段名不一样：/flash-sales 列表里叫 price，详情兜底对象里叫 basePrice。
    const flashBasePrice = computed(() => {
      const sale = flashSale.value;
      const d = appCtx.productDetail.data;
      return Number(
        (sale && (sale.basePrice || sale.price)) || (d && d.originalPrice) || 0
      );
    });
    // 秒杀价：**以 flashSale 为准**（详情接口透出的 flashSaleId/flashPrice 优先，
    // 拿不到时用全局秒杀列表兜底 —— 名额抢完或详情命中旧缓存时后端可能不再透出 flashSaleId，
    // 那时不能掉进会员折扣分支，否则「秒杀商品」会挂上金卡 9.5 折）。
    // 后端 applyRunningFlashPrice 已经把 price 换成秒杀价、originalPrice 换成原售价，
    // 所以前端不需要、也不能再拿「秒杀价 vs 售价/会员价的较低者」去判高低 ——
    // 那个比较在 price 已被换成秒杀价之后退化成 `139 < 139`，永远 false，秒杀永远不生效。
    // 走规格时按折扣率套到规格价上（规格价 × 秒杀价/原售价），与后端 FlashSale.flashPriceFor 一致。
    const flashPrice = computed(() => {
      const sale = flashSale.value;
      const fp = Number((sale && sale.flashPrice) || 0);
      if (!(fp > 0)) return 0;
      const skuRaw = appCtx.selectedSkuPrice?.value;
      if (skuRaw != null) {
        const raw = Number(skuRaw);
        const base = flashBasePrice.value;
        if (raw > 0 && base > 0) return Math.round((raw * fp / base) * 100) / 100;
        return raw;
      }
      return fp;
    });
    // 命中秒杀时的「对照原价」（划线价）：必须是打折前的基准价。
    // 走规格用规格价本身（它已是原价口径），否则用原售价。
    // ⚠️ 不能用 data.price —— 它现在就是秒杀价，划线会和主价一模一样。
    const flashOrigin = computed(() => {
      if (!flashPrice.value) return 0;
      const skuRaw = appCtx.selectedSkuPrice?.value;
      const base = skuRaw != null ? Number(skuRaw) : flashBasePrice.value;
      return base > flashPrice.value ? base : 0;
    });
    // 会员价：仅在低于售价时展示；秒杀更低时不展示，避免两个价签互相打架。
    // 选了「单独定价的规格」时按后端口径不叠加会员价（规格价优先）。
    const memberPrice = computed(() => {
      if (appCtx.selectedSkuPrice?.value != null) return 0;
      const mp = Number(appCtx.productDetail.data?.memberPrice || 0);
      const price = Number(appCtx.effectiveDetailPrice?.value ?? appCtx.productDetail.data?.price ?? 0);
      if (!(mp > 0 && mp < price)) return 0;
      return flashPrice.value > 0 && flashPrice.value < mp ? 0 : mp;
    });
    // 收藏状态：复用 appCtx 的 favoriteIds，收藏/取消后立即反映
    const favorited = computed(() => (typeof appCtx.isFavorite === 'function'
      ? appCtx.isFavorite(appCtx.productDetail.data?.id)
      : false));
    // 登录会员的实付价视图（与后端 unitPriceFor 同口径）：作用于「已选单价」(规格价或基础价)，
    // 默认规格也照常享会员折扣，保证 详情→购物车 价格一致。
    // ⚠️ 秒杀生效时一律 null —— 秒杀商品没有会员价这一说，秒杀价已是最低价。
    const memberView = computed(() => {
      if (flashPrice.value) return null;
      const unit = Number(appCtx.selectedSkuPrice?.value ?? appCtx.productDetail.data?.price ?? 0);
      const mp = Number(appCtx.productDetail.data?.memberPrice ?? 0);
      // 【单一基准 = 售价】不再传吊牌价：会员视图的对照价就是当前单价（售价/规格价）
      return (typeof appCtx.memberUnitView === 'function') ? appCtx.memberUnitView(unit, mp) : null;
    });
    // 当前生效单价（含规格价/会员价）：供主价与折扣率计算对照
    const detailPrice = computed(() => {
      if (flashPrice.value) return flashPrice.value;   // 秒杀价优先，绝不叠会员折扣
      if (memberView.value) return memberView.value.price;
      return Number(appCtx.effectiveDetailPrice?.value ?? appCtx.productDetail.data?.price ?? 0);
    });
    // 对照原价（划线价）：会员看「非会员价」作为对照；否则看吊牌价（有折扣才显示）
    const detailOrigin = computed(() => {
      if (memberView.value) return memberView.value.original;
      const orig = Number(appCtx.selectedSkuOriginalPrice?.value ?? appCtx.productDetail.data?.originalPrice ?? 0);
      return orig > detailPrice.value ? orig : 0;
    });
    // 售价（非会员实付价）：规格价优先，否则商品售价 —— 「省¥X」与划线价的对照基准
    const salePrice = computed(() => Number(
      appCtx.effectiveDetailPrice?.value ?? appCtx.productDetail.data?.price ?? 0,
    ));
    // 「省¥X」= 售价 − 实付（detailPrice 已是会员/规格后的实付价）。
    // ⚠️ 2026-10-12 用户反馈：原先用吊牌价（detailOrigin）做基准，等于把运营标的虚高
    // 也算成让利，用户拿结算页一核对就对不上。非会员实付=售价 → 自动为 0 不显示；
    // 会员让利按 10-06 口径不列「已省」，由「普通价」对照 + 等级标签表达。
    const saveVsSale = computed(() => {
      const pay = Number(detailPrice.value || 0);
      return salePrice.value > pay ? salePrice.value - pay : 0;
    });
    // 动态设置浏览器标题：进入商品详情时改为「商品名 - 好玛特鲜生」，便于分享/SEO/多标签区分。
    watch(() => appCtx.productDetail.data?.name, (name) => {
      document.title = name ? `${name} - 好玛特鲜生` : '好玛特鲜生';
    }, { immediate: true });
    return { ...appCtx, detailRating, detailTagList, memberPrice, favorited, flashSale, flashPrice, flashOrigin, detailPrice, detailOrigin, memberView, salePrice, saveVsSale, flashCapped, flashCappedReason, flashMyLeft, flashAllLeft, qtyOverQuota, flashQuotaShortMsg, buyDisabledTitle, openOriginalProduct, addCartLabel, buyNowLabel };
  }
};
</script>
