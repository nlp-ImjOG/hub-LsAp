<script setup>
import { nextTick, onMounted, ref } from 'vue'

const SESSION_KEY = 'kefu-session-id'

const messages = ref([])
const input = ref('')
const sending = ref(false)
const sessionId = ref(localStorage.getItem(SESSION_KEY) || '')
const keyMissing = ref(false)
const listRef = ref(null)

const STATUS_TAG = {
  shopping: (m) => m.category || '购物',
  non_shopping: () => '非购物',
  low_confidence: () => '需澄清',
  busy: () => '服务繁忙',
  error: () => '请求失败',
}

function tagFor(message) {
  const build = STATUS_TAG[message.status]
  return build ? build(message) : ''
}

function scrollToBottom() {
  nextTick(() => {
    if (listRef.value) listRef.value.scrollTop = listRef.value.scrollHeight
  })
}

async function send() {
  const text = input.value.trim()
  if (!text || sending.value) return

  messages.value.push({ role: 'user', text })
  input.value = ''
  sending.value = true
  scrollToBottom()

  try {
    const response = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text, session_id: sessionId.value || null }),
    })
    const body = await response.json().catch(() => ({}))
    if (!response.ok) {
      throw new Error(body.detail || `HTTP ${response.status}`)
    }
    sessionId.value = body.session_id
    localStorage.setItem(SESSION_KEY, body.session_id)
    messages.value.push({
      role: 'bot',
      text: body.reply,
      category: body.category,
      status: body.status,
    })
  } catch (error) {
    messages.value.push({ role: 'bot', text: `连接后端失败：${error.message}`, status: 'error' })
  } finally {
    sending.value = false
    scrollToBottom()
  }
}

function clearChat() {
  messages.value = []
  sessionId.value = ''
  localStorage.removeItem(SESSION_KEY)
  input.value = ''
}

onMounted(async () => {
  try {
    const response = await fetch('/api/health')
    const body = await response.json()
    keyMissing.value = body.key_set === false
  } catch {
    keyMissing.value = true
  }
})
</script>

<template>
  <div class="page">
    <section class="chat">
      <header class="chat-header">
        <div class="brand">
          <span class="dot"></span>
          <h1>客服机器人</h1>
        </div>
        <button class="ghost" type="button" @click="clearChat">清空对话</button>
      </header>

      <p v-if="keyMissing" class="banner">后端未配置 API Key，回复可能失败。</p>

      <div ref="listRef" class="messages">
        <p v-if="!messages.length" class="empty">你好，我是客服机器人，请问有什么可以帮你？</p>

        <div
          v-for="(message, index) in messages"
          :key="index"
          class="row"
          :class="message.role"
        >
          <div class="avatar">{{ message.role === 'user' ? '我' : '客' }}</div>
          <div class="bubble">
            <span v-if="tagFor(message)" class="tag">{{ tagFor(message) }}</span>
            <p class="text">{{ message.text }}</p>
          </div>
        </div>

        <div v-if="sending" class="row bot">
          <div class="avatar">客</div>
          <div class="bubble typing">正在输入…</div>
        </div>
      </div>

      <form class="composer" @submit.prevent="send">
        <input
          v-model="input"
          type="text"
          maxlength="500"
          placeholder="请输入你的问题，例如：这个耳机有货吗？"
          :disabled="sending"
        />
        <button type="submit" :disabled="sending || !input.trim()">发送</button>
      </form>
    </section>
  </div>
</template>
