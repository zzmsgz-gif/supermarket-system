<template>
  <view class="login" :class="{ 'is-register': mode === 'register' }">
    <view class="logo-wrap">
      <image class="logo-img" src="/static/logo-icon.png" mode="aspectFit" />
      <text class="logo-name">{{ BRAND_NAME }}</text>
    </view>
    <!-- H5（浏览器部署版）没有微信登录能力，整块隐藏，只留下面的账号密码登录。
         这样发给别人看的网页版不会出现一个点了必然失败的绿色按钮。 -->
    <button v-if="!isBrowser && mode === 'login'" class="wx-btn" @click="onWechatLogin">微信一键登录</button>
    <!-- 合规要求：登录动作前必须由用户主动勾选同意协议（2026-11-22 用户要求）。
         勾选框自绘 —— 小程序原生 checkbox 的尺寸/取色跟主色对不齐，H5 与小程序表现也差得多。
         协议名可点，跳 legal 页看全文（后端 docKey 会 toUpperCase，传小写即可）。
         注册同样要这道闸（后端不校验勾选，属于前端合规闸门），所以登录/注册共用这一个勾选状态。 -->
    <view class="agree-row">
      <view class="agree-box" :class="{ on: agreed }" @click="agreed = !agreed">
        <text v-if="agreed" class="agree-tick">✓</text>
      </view>
      <text class="agree-text" @click="agreed = !agreed">我已阅读并同意</text>
      <text class="agree-link" @click.stop="openDoc('terms')">《用户协议》</text>
      <text class="agree-text">和</text>
      <text class="agree-link" @click.stop="openDoc('privacy')">《隐私政策》</text>
    </view>
    <!-- 仅浏览器(H5)环境：微信登录在普通浏览器不可用，这里给账号密码登录 / 注册，
         用自己的线上账号登进来预览（H5 预览可经 MINI_API_TARGET 连线上后端）。
         小程序运行时没有 window，isBrowser=false，这块不渲染，小程序只有微信登录
         —— 微信一键登录会按 openid 自动建号，本来也不需要"注册"这一步。 -->
    <view v-if="isBrowser" class="pwd-box">
      <!-- ===== 登录 ===== -->
      <block v-if="mode === 'login'">
        <input v-model="pwdForm.username" class="pwd-input" placeholder="用户名" :disabled="pwdLoading" />
        <input v-model="pwdForm.password" class="pwd-input" type="password" placeholder="密码" :disabled="pwdLoading" @confirm="onPasswordLogin" />
        <button class="pwd-btn" :disabled="pwdLoading" @click="onPasswordLogin">{{ pwdLoading ? '登录中…' : '账号密码登录' }}</button>
        <view class="switch-row">
          <text class="switch-text">还没有账号？</text>
          <text class="switch-link" @click="toRegister">立即注册</text>
        </view>
      </block>

      <!-- ===== 注册 =====
           字段与校验口径完全对齐 PC 端 pages/LoginPage.vue + useAuth.validateRegisterForm：
           用户名 ^[A-Za-z0-9_]{3,20}$ / 密码 ≥6 / 两次一致 / 昵称视觉宽度 ≤12 列 /
           手机号必填 ^1[3-9]\d{9}$ / 邮箱选填。
           错误挂在字段下方（不用 toast 一次糊一句），后端 409 也按关键字回填到对应字段。 -->
      <block v-else>
        <view class="field">
          <input v-model="regForm.username" class="pwd-input" placeholder="用户名（字母/数字/下划线，3-20 位）"
                 :disabled="regLoading" :class="{ 'has-err': errors.username }" />
          <text v-if="errors.username" class="field-err">{{ errors.username }}</text>
        </view>
        <view class="field">
          <input v-model="regForm.password" class="pwd-input" type="password" placeholder="密码（至少 6 位）"
                 :disabled="regLoading" :class="{ 'has-err': errors.password }" />
          <text v-if="errors.password" class="field-err">{{ errors.password }}</text>
        </view>
        <view class="field">
          <input v-model="regForm.confirmPassword" class="pwd-input" type="password" placeholder="再次输入密码"
                 :disabled="regLoading" :class="{ 'has-err': errors.confirmPassword }" />
          <text v-if="errors.confirmPassword" class="field-err">{{ errors.confirmPassword }}</text>
        </view>
        <view class="field">
          <input v-model="regForm.nickname" class="pwd-input" placeholder="昵称（选填，不填就用用户名）"
                 maxlength="12" :disabled="regLoading" :class="{ 'has-err': errors.nickname }" />
          <text v-if="errors.nickname" class="field-err">{{ errors.nickname }}</text>
        </view>
        <view class="field">
          <input v-model="regForm.phone" class="pwd-input" type="number" placeholder="手机号（用于收货通知）"
                 maxlength="11" :disabled="regLoading" :class="{ 'has-err': errors.phone }" />
          <text v-if="errors.phone" class="field-err">{{ errors.phone }}</text>
        </view>
        <view class="field">
          <input v-model="regForm.email" class="pwd-input" placeholder="邮箱（选填）"
                 :disabled="regLoading" :class="{ 'has-err': errors.email }" />
          <text v-if="errors.email" class="field-err">{{ errors.email }}</text>
        </view>
        <button class="pwd-btn" :disabled="regLoading" @click="onRegister">{{ regLoading ? '注册中…' : '注册并领取新人券' }}</button>
        <view class="switch-row">
          <text class="switch-text">已有账号？</text>
          <text class="switch-link" @click="toLogin">返回登录</text>
        </view>
      </block>
    </view>
    <!-- 2026-11-08 按用户要求移除：「（首期未接入真实微信支付）」这类开发期说明不该出现在用户界面。
         2026-11-26 同样移除「浏览器预览请用账号密码登录」那条 —— H5 版是要给别人看的成品，
         不该出现"预览""开发者工具"这类字眼。 -->
  </view>
</template>

<script setup>
import { reactive, ref } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { register, wechatLogin } from '@/api/auth'
import { request } from '@/api/request'
import { setAuth } from '@/store/auth'
import { BRAND_NAME } from '@/config'
import { NICKNAME_MAX_COLUMNS, NICKNAME_TOO_WIDE, nicknameColumns } from '@/utils/format'

// 仅浏览器(H5)环境才有 window；小程序运行时无 window，isBrowser=false，账号密码登录/注册块不渲染
const isBrowser = typeof window !== 'undefined'

// ===== 协议勾选（登录、注册都必经）=====
// 每次进登录页都要重新勾：不做本地记忆，避免"上次勾过"变成变相默认同意。
const agreed = ref(false)

function openDoc(docKey) {
  uni.navigateTo({ url: '/pages/legal/legal?docKey=' + docKey })
}

/** 登录入口这道闸：没勾就不发请求，直接提示 */
function ensureAgreed() {
  if (agreed.value) return true
  uni.showToast({ title: '请先阅读并同意用户协议和隐私政策', icon: 'none' })
  return false
}

async function onWechatLogin() {
  if (!ensureAgreed()) return
  uni.showLoading({ title: '登录中' })
  try {
    // uni.login 返回 Promise，code 用于后端换取 openid
    const { code } = await uni.login({ provider: 'weixin' })
    await wechatLogin(code)
    uni.hideLoading()
    uni.showToast({ title: '登录成功', icon: 'success' })
    uni.switchTab({ url: '/pages/index/index' })
  } catch (e) {
    uni.hideLoading()
    uni.showToast({ title: (e && e.message) || '登录失败', icon: 'none' })
  }
}

// H5 账号密码登录：直接走后端 /auth/login（2026-11-07 替换掉原先写死 dev_preview 的「预览登录」——
// 那个会自动注册固定手机号 13800000000，一撞就登录不了，还会往目标库里塞测试账号）
const pwdForm = reactive({ username: '', password: '' })
const pwdLoading = ref(false)

async function onPasswordLogin() {
  if (pwdLoading.value) return
  if (!ensureAgreed()) return
  const username = pwdForm.username.trim()
  if (!username || !pwdForm.password) {
    uni.showToast({ title: '请输入用户名和密码', icon: 'none' })
    return
  }
  pwdLoading.value = true
  uni.showLoading({ title: '登录中' })
  try {
    const res = await request('/auth/login', {
      method: 'POST',
      data: { username, password: pwdForm.password },
      auth: false
    })
    setAuth(res.token, res.user)
    uni.hideLoading()
    uni.showToast({ title: '登录成功', icon: 'success' })
    uni.switchTab({ url: '/pages/index/index' })
  } catch (e) {
    uni.hideLoading()
    uni.showToast({ title: (e && e.message) || '登录失败', icon: 'none' })
  } finally {
    pwdLoading.value = false
  }
}

// ===== 注册（2026-12-09 用户要求加在登录页）=====
// 只做在 H5 这一块：小程序侧是微信一键登录按 openid 自动建号，没有"注册"这个动作。
const mode = ref('login') // 'login' | 'register'

const regForm = reactive({
  username: '',
  password: '',
  confirmPassword: '',
  nickname: '',
  phone: '',
  email: ''
})
const errors = reactive({
  username: '',
  password: '',
  confirmPassword: '',
  nickname: '',
  phone: '',
  email: ''
})
const regLoading = ref(false)

// 与后端 RegisterRequest / PC 端 useAuth 同一套规则，别各自放宽或收紧
const USERNAME_RE = /^[A-Za-z0-9_]{3,20}$/
const PHONE_RE = /^1[3-9]\d{9}$/
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

function clearErrors() {
  Object.keys(errors).forEach((k) => { errors[k] = '' })
}

function validateRegister() {
  clearErrors()
  const username = regForm.username.trim()
  const nick = regForm.nickname.trim()
  // 手机号先清掉空格/横线/括号（手机通讯录粘贴常带这些），再按纯数字校验
  const phone = regForm.phone.replace(/[\s\-()（）]/g, '')
  const email = regForm.email.trim()

  if (!username) errors.username = '请输入用户名'
  else if (!USERNAME_RE.test(username)) errors.username = '用户名只能包含字母、数字、下划线，长度 3-20 位'

  if (!regForm.password) errors.password = '请输入密码'
  else if (regForm.password.length < 6) errors.password = '密码至少 6 位'
  else if (regForm.password.length > 50) errors.password = '密码不能超过 50 位'

  if (regForm.confirmPassword !== regForm.password) errors.confirmPassword = '两次输入的密码不一致'

  if (nick && nicknameColumns(nick) > NICKNAME_MAX_COLUMNS) errors.nickname = NICKNAME_TOO_WIDE

  if (!phone) errors.phone = '请输入手机号'
  else if (!/^\d+$/.test(phone)) errors.phone = '手机号只能填数字'
  else if (phone.length !== 11) errors.phone = '手机号应为 11 位数字'
  else if (!PHONE_RE.test(phone)) errors.phone = '手机号格式不正确'

  if (email && !EMAIL_RE.test(email)) errors.email = '邮箱格式不正确'

  return !Object.keys(errors).some((k) => errors[k])
}

function toRegister() {
  mode.value = 'register'
  clearErrors()
  uni.setNavigationBarTitle({ title: '注册' })
}

function toLogin() {
  mode.value = 'login'
  clearErrors()
  uni.setNavigationBarTitle({ title: '登录' })
}

async function onRegister() {
  if (regLoading.value) return
  // 先校验字段（错误直接显示在各自输入框下方），再拦协议勾选
  if (!validateRegister()) return
  if (!agreed.value) {
    uni.showToast({ title: '请先勾选上方「我已阅读并同意」', icon: 'none' })
    return
  }

  const username = regForm.username.trim()
  const nick = regForm.nickname.trim()
  const phone = regForm.phone.replace(/[\s\-()（）]/g, '')
  const email = regForm.email.trim()

  regLoading.value = true
  uni.showLoading({ title: '注册中' })
  try {
    // 后端注册即登录（返回 token + user），api 层的 register() 已顺手 setAuth，
    // 并自动发放新人券（AuthService.issueWelcome）
    await register({
      username,
      password: regForm.password,
      nickname: nick || username,
      phone,
      email
    })
    uni.hideLoading()
    uni.showToast({ title: '注册成功，新人券已到账', icon: 'none' })
    uni.switchTab({ url: '/pages/index/index' })
  } catch (e) {
    uni.hideLoading()
    const msg = (e && e.message) || '注册失败，请稍后重试'
    // 后端 409 文案是「用户名已存在 / 手机号已被注册 / 邮箱已被注册」，
    // 挂回对应字段比弹一句 toast 更容易让人知道改哪个（同 PC 端做法）
    if (msg.includes('用户名')) errors.username = msg
    else if (msg.includes('手机')) errors.phone = msg
    else if (msg.includes('邮箱')) errors.email = msg
    else uni.showToast({ title: msg, icon: 'none' })
  } finally {
    regLoading.value = false
  }
}

// 页面每次进来都复位成登录态：从首页退出登录再回来时不该停在注册页，
// 导航标题也要跟着复位（切换过一次后标题会留在「注册」）
onLoad(() => {
  mode.value = 'login'
  clearErrors()
  uni.setNavigationBarTitle({ title: '登录' })
})
</script>

<style scoped>
.login {
  padding: 120rpx 60rpx;
  text-align: center;
}
/* 注册要放 6 个字段，页面会长出一屏，顶部留白收一点，少滚一截 */
.login.is-register {
  padding-top: 64rpx;
}
.logo-wrap {
  display: flex;
  flex-direction: column;
  align-items: center;
  margin-bottom: 80rpx;
}
/* 注册模式 logo 也收紧，否则字段全被顶到首屏外 */
.login.is-register .logo-wrap {
  margin-bottom: 44rpx;
}
.logo-img {
  width: 140rpx;
  height: 140rpx;
  border-radius: 32rpx;
}
.logo-name {
  margin-top: 24rpx;
  font-size: 40rpx;
  font-weight: 600;
  color: #1F2937;
  letter-spacing: 2rpx;
}
.wx-btn {
  /* 微信一键登录按钮保持微信品牌绿 —— 这是微信侧的视觉规范，
     不要跟项目主色 #0F6E56 统一（2026-11-08 批量改色时差点误伤） */
  background: #07c160;
  color: #fff;
  border-radius: 48rpx;
}
/* 协议勾选行：紧贴登录按钮下方，两行内自动换行居中，不挤在按钮里 */
.agree-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  margin-top: 28rpx;
  font-size: 24rpx;
  line-height: 1.7;
  color: #6B7280;
}
.agree-box {
  width: 30rpx;
  height: 30rpx;
  margin-right: 10rpx;
  border: 2rpx solid #C7CDD6;
  border-radius: 8rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  box-sizing: border-box;
}
.agree-box.on {
  background: #0F6E56;
  border-color: #0F6E56;
}
.agree-tick {
  color: #fff;
  font-size: 22rpx;
  line-height: 1;
}
.agree-link {
  color: #0F6E56;
}
.tip {
  margin-top: 40rpx;
  color: #999;
  font-size: 24rpx;
}
.pwd-box {
  margin-top: 40rpx;
  padding: 30rpx 28rpx;
  background: #fff;
  border-radius: 16rpx;
  box-shadow: 0 4rpx 16rpx rgba(0, 0, 0, 0.06);
}
.pwd-input {
  height: 84rpx;
  padding: 0 24rpx;
  margin-bottom: 20rpx;
  background: #faf8f3;
  border: 1rpx solid #e8e4da;
  border-radius: 12rpx;
  font-size: 28rpx;
  text-align: left;
}
/* 注册字段：间距交给 .field，输入框自己不再留底边，否则错误文案离下一个框太远 */
.field {
  margin-bottom: 20rpx;
}
.field .pwd-input {
  margin-bottom: 0;
}
.field .pwd-input.has-err {
  border-color: #C0392B;
}
.field-err {
  display: block;
  margin-top: 8rpx;
  padding-left: 8rpx;
  font-size: 22rpx;
  line-height: 1.5;
  color: #C0392B;
  text-align: left;
}
.pwd-btn {
  margin-top: 6rpx;
  background: #0f6e56;
  color: #fff;
  border-radius: 48rpx;
}
.pwd-btn[disabled] {
  opacity: 0.6;
}
/* 登录 / 注册互切的那行小字 */
.switch-row {
  display: flex;
  align-items: center;
  justify-content: center;
  margin-top: 24rpx;
  font-size: 24rpx;
  color: #6B7280;
}
.switch-link {
  margin-left: 8rpx;
  color: #0F6E56;
  font-weight: 600;
}
.dev-tip {
  margin-top: 16rpx;
  color: #8a8378;
}
</style>
