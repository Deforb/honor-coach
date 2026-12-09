<script setup>
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'

const api = '/api'
const fileInput = ref(null)
const videoElement = ref(null)
const selectedFile = ref(null)
const video = ref(null)
const previewUrl = ref('')
const history = ref([])
const currentAnalysis = ref(null)
const uploadError = ref('')
const analysisError = ref('')
const isUploading = ref(false)
const isAnalyzing = ref(false)
const isVideoLoading = ref(false)
const videoError = ref('')
const isDragging = ref(false)
const health = ref(null)
let pollTimer = null
let previewTimer = null

const form = reactive({
  targetTime: '08:36',
  hero: '',
  lane: '中路',
  mode: 'standard',
})

const stages = [
  { key: 'queued', label: '排队中' },
  { key: 'extracting', label: '提取关键画面' },
  { key: 'perceiving', label: '识别游戏状态' },
  { key: 'deciding', label: '评估候选决策' },
  { key: 'validating', label: '校验证据与结果' },
  { key: 'completed', label: '分析完成' },
]

const activeStageIndex = computed(() => {
  const status = currentAnalysis.value?.status
  const index = stages.findIndex((stage) => stage.key === status)
  return index >= 0 ? index : 0
})

const videoUrl = computed(() => previewUrl.value)
const isReady = computed(() => Boolean(video.value) && !isUploading.value && !isAnalyzing.value)
const result = computed(() => currentAnalysis.value?.result || null)
const isMock = computed(() => result.value?.provider_namespace === 'mock')

function formatSeconds(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const remainder = total % 60
  if (hours > 0) {
    return [hours, minutes, remainder].map((value) => String(value).padStart(2, '0')).join(':')
  }
  return [minutes, remainder].map((value) => String(value).padStart(2, '0')).join(':')
}

function formatDate(value) {
  if (!value) return '—'
  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(value))
}

async function request(path, options = {}) {
  const response = await fetch(`${api}${path}`, options)
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error(payload.detail || `请求失败（${response.status}）`)
  }
  return payload
}

async function loadHistory() {
  try {
    history.value = await request('/analysis')
  } catch (error) {
    analysisError.value = error.message
  }
}

async function loadHealth() {
  try {
    health.value = await request('/health')
  } catch {
    health.value = null
  }
}

function openFilePicker() {
  fileInput.value?.click()
}

function onFileChange(event) {
  const [file] = event.target.files || []
  if (file) selectFile(file)
}

function onDrop(event) {
  isDragging.value = false
  const [file] = event.dataTransfer.files || []
  if (file) selectFile(file)
}

function selectFile(file) {
  const supported = ['video/mp4', 'video/quicktime', 'video/webm', 'video/x-matroska', 'video/x-flv']
  const suffix = file.name.split('.').pop()?.toLowerCase()
  if (!supported.includes(file.type) && !['mp4', 'mov', 'mkv', 'webm', 'flv'].includes(suffix)) {
    uploadError.value = '请选择 MP4、MOV、MKV、WebM 或 FLV 视频。'
    return
  }
  selectedFile.value = file
  uploadError.value = ''
  currentAnalysis.value = null
  previewUrl.value = ''
  videoError.value = ''
  isVideoLoading.value = true
  uploadVideo()
}

async function uploadVideo() {
  if (!selectedFile.value) return
  isUploading.value = true
  uploadError.value = ''
  const data = new FormData()
  data.append('file', selectedFile.value)
  try {
    video.value = await request('/videos', { method: 'POST', body: data })
    form.targetTime = '00:00'
    preparePreview(video.value.id)
  } catch (error) {
    video.value = null
    uploadError.value = error.message
  } finally {
    isUploading.value = false
  }
}

async function preparePreview(videoId) {
  window.clearTimeout(previewTimer)
  isVideoLoading.value = true
  videoError.value = ''
  try {
    const started = await request(`/videos/${videoId}/preview`, { method: 'POST' })
    if (started.status === 'ready') {
      previewUrl.value = started.url
      isVideoLoading.value = false
      return
    }
    pollPreview(videoId)
  } catch (error) {
    isVideoLoading.value = false
    videoError.value = error.message
  }
}

function pollPreview(videoId) {
  window.clearTimeout(previewTimer)
  previewTimer = window.setTimeout(async () => {
    try {
      const state = await request(`/videos/${videoId}/preview`)
      if (state.status === 'ready') {
        previewUrl.value = state.url
        isVideoLoading.value = false
        return
      }
      if (state.status === 'failed') {
        isVideoLoading.value = false
        videoError.value = state.error || '视频预览生成失败。'
        return
      }
      pollPreview(videoId)
    } catch (error) {
      isVideoLoading.value = false
      videoError.value = error.message
    }
  }, 900)
}

function syncTargetTime() {
  if (!videoElement.value || !video.value) return
  form.targetTime = formatSeconds(videoElement.value.currentTime)
}

function seekToTarget() {
  if (!videoElement.value || !video.value) return
  const parts = form.targetTime.split(':').map(Number)
  const seconds = parts.length === 3
    ? parts[0] * 3600 + parts[1] * 60 + parts[2]
    : parts.length === 2
      ? parts[0] * 60 + parts[1]
      : parts[0]
  if (Number.isFinite(seconds)) videoElement.value.currentTime = seconds
}

async function startAnalysis(forceRefresh = false) {
  if (!video.value || isAnalyzing.value) return
  analysisError.value = ''
  isAnalyzing.value = true
  try {
    currentAnalysis.value = await request('/analysis', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        video_id: video.value.id,
        target_time: form.targetTime,
        player_hero: form.hero,
        player_lane: form.lane,
        mode: form.mode,
        force_refresh: forceRefresh,
      }),
    })
    if (['completed', 'failed'].includes(currentAnalysis.value.status)) {
      isAnalyzing.value = false
      return
    }
    pollAnalysis(currentAnalysis.value.id)
  } catch (error) {
    analysisError.value = error.message
    isAnalyzing.value = false
  }
}

function onVideoLoaded() {
  isVideoLoading.value = false
  videoError.value = ''
}

function onVideoError() {
  isVideoLoading.value = false
  videoError.value = '视频预览失败，请确认后端服务正在运行，或检查录像编码是否可转换。'
}

function pollAnalysis(analysisId) {
  window.clearTimeout(pollTimer)
  pollTimer = window.setTimeout(async () => {
    try {
      currentAnalysis.value = await request(`/analysis/${analysisId}`)
      if (['completed', 'failed'].includes(currentAnalysis.value.status)) {
        isAnalyzing.value = false
        await loadHistory()
        return
      }
      pollAnalysis(analysisId)
    } catch (error) {
      analysisError.value = error.message
      isAnalyzing.value = false
    }
  }, 900)
}

async function openHistory(item) {
  try {
    currentAnalysis.value = await request(`/analysis/${item.id}`)
    video.value = await request(`/videos/${item.video_id}`)
    previewUrl.value = ''
    await preparePreview(video.value.id)
    form.targetTime = formatSeconds(item.target_seconds)
    form.hero = item.player_hero
    form.lane = item.player_lane
    form.mode = item.mode
    isAnalyzing.value = !['completed', 'failed'].includes(currentAnalysis.value.status)
    if (isAnalyzing.value) pollAnalysis(item.id)
  } catch (error) {
    analysisError.value = error.message
  }
}

function reportUrl() {
  return currentAnalysis.value ? `${api}/analysis/${currentAnalysis.value.id}/report.md` : '#'
}

onMounted(() => {
  loadHistory()
  loadHealth()
})

onUnmounted(() => window.clearTimeout(pollTimer))
onUnmounted(() => window.clearTimeout(previewTimer))
</script>

<template>
  <div class="app-shell">
    <header class="topbar">
      <div class="brand">
        <div class="brand-mark" aria-hidden="true">HC</div>
        <div>
          <div class="brand-name">HonorCoach</div>
          <div class="brand-subtitle">王者荣耀 · AI 决策分析</div>
        </div>
      </div>
      <div class="topbar-status">
        <span class="status-dot" :class="{ offline: !health }"></span>
        {{ health ? '分析服务在线' : '正在连接分析服务' }}
        <span class="version-pill">MVP 0.1</span>
      </div>
    </header>

    <main class="workspace">
      <section class="hero-row">
        <div>
          <p class="eyebrow">REPLAY INTELLIGENCE</p>
          <h1>把每一个关键时刻，<span>复盘成下一次优势。</span></h1>
          <p class="hero-copy">上传实战录像，锁定一个决策瞬间，HonorCoach 会先还原画面中的局势，再给出有证据的行动建议。</p>
        </div>
        <div class="hero-note">
          <span class="note-line"></span>
          <span>只使用目标时间点及之前的画面</span>
        </div>
      </section>

      <section class="content-grid">
        <aside class="control-column">
          <div class="panel upload-panel">
            <div class="panel-heading">
              <div>
                <p class="panel-kicker">STEP 01</p>
                <h2>上传录像</h2>
              </div>
              <span class="step-count">01</span>
            </div>
            <button
              class="dropzone"
              :class="{ dragging: isDragging, filled: video }"
              type="button"
              @click="openFilePicker"
              @dragover.prevent="isDragging = true"
              @dragleave.prevent="isDragging = false"
              @drop.prevent="onDrop"
            >
                <input ref="fileInput" type="file" accept=".mp4,.mov,.mkv,.webm,.flv,video/*" @change="onFileChange" />
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M12 16V4m0 0L7.5 8.5M12 4l4.5 4.5M5 14v4.5A1.5 1.5 0 0 0 6.5 20h11a1.5 1.5 0 0 0 1.5-1.5V14" />
              </svg>
              <strong v-if="isUploading">正在读取录像…</strong>
              <strong v-else-if="video">{{ video.filename }}</strong>
              <strong v-else>拖入录像或点击选择</strong>
              <span v-if="video">{{ formatSeconds(video.duration_seconds) }} · {{ video.width }}×{{ video.height }}</span>
              <span v-else>MP4 · MOV · MKV · WebM · FLV</span>
            </button>
            <p v-if="uploadError" class="error-text">{{ uploadError }}</p>
          </div>

          <div class="panel form-panel">
            <div class="panel-heading">
              <div>
                <p class="panel-kicker">STEP 02</p>
                <h2>定义分析点</h2>
              </div>
              <span class="step-count">02</span>
            </div>
            <label class="field-label" for="target-time">视频时间点</label>
            <div class="time-input-wrap">
              <input id="target-time" v-model="form.targetTime" class="text-input time-input" type="text" placeholder="08:36" @blur="seekToTarget" />
              <span>播放时间</span>
            </div>
            <p class="field-hint">支持秒数、MM:SS、HH:MM:SS。点击视频进度条也可以定位。</p>
            <label class="field-label" for="hero">当前英雄</label>
            <input id="hero" v-model="form.hero" class="text-input" type="text" placeholder="例如：不知火舞" />
            <label class="field-label" for="lane">分路</label>
            <select id="lane" v-model="form.lane" class="text-input">
              <option>对抗路</option>
              <option>打野</option>
              <option>中路</option>
              <option>发育路</option>
              <option>游走</option>
              <option>未指定</option>
            </select>
            <div class="mode-toggle" aria-label="分析模式">
              <button type="button" :class="{ selected: form.mode === 'standard' }" @click="form.mode = 'standard'">
                <strong>标准模式</strong>
                <span>多粒度抽帧 · 两阶段分析</span>
              </button>
              <button type="button" :class="{ selected: form.mode === 'fast' }" @click="form.mode = 'fast'">
                <strong>快速模式</strong>
                <span>少量画面 · 快速验证</span>
              </button>
            </div>
          </div>

          <button class="primary-button" type="button" :disabled="!isReady" @click="startAnalysis(false)">
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="m13 3-9 11h7l-1 7 9-11h-7l1-7Z" />
            </svg>
            {{ isAnalyzing ? '正在分析…' : '分析当前决策' }}
          </button>
          <p v-if="analysisError" class="error-text analysis-error">{{ analysisError }}</p>
        </aside>

        <div class="main-column">
          <section class="panel video-panel">
            <div class="panel-heading compact">
              <div>
                <p class="panel-kicker">VIDEO REVIEW</p>
                <h2>录像预览</h2>
              </div>
              <button class="ghost-button" type="button" :disabled="!video" @click="seekToTarget">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 8v4l2.5 2.5M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z" /></svg>
                跳转分析点
              </button>
            </div>
            <div class="video-stage">
              <video
                v-if="video && videoUrl"
                ref="videoElement"
                :src="videoUrl"
                controls
                playsinline
                @loadstart="isVideoLoading = true"
                @loadeddata="onVideoLoaded"
                @canplay="onVideoLoaded"
                @error="onVideoError"
                @timeupdate="syncTargetTime"
              ></video>
              <div v-if="video && isVideoLoading" class="video-loading" role="status">
                <span class="video-loading-spinner"></span>
                正在准备视频预览，较大的录像可能需要一些时间…
              </div>
              <div v-if="!video" class="empty-video">
                <div class="empty-video-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="m8 5 11 7-11 7V5Z" /></svg>
                </div>
                <strong>上传录像后开始预览</strong>
                <span>视频将在本地服务中处理，原文件不会发送给前端以外的服务。</span>
              </div>
            </div>
            <p v-if="videoError" class="error-text video-error">{{ videoError }}</p>
            <div v-if="video" class="video-meta">
              <span><i class="meta-dot"></i>{{ video.filename }}</span>
              <span>{{ formatSeconds(video.duration_seconds) }}</span>
              <span>{{ video.fps.toFixed(1) }} FPS</span>
              <span>{{ video.width }}×{{ video.height }}</span>
            </div>
          </section>

          <section v-if="currentAnalysis && !result" class="panel progress-panel">
            <div class="panel-heading compact">
              <div>
                <p class="panel-kicker">ANALYSIS PIPELINE</p>
                <h2>{{ currentAnalysis.status === 'failed' ? '分析未完成' : '正在还原这个瞬间' }}</h2>
              </div>
              <span class="stage-label">{{ currentAnalysis.stage }}</span>
            </div>
            <div class="stage-list">
              <div v-for="(stage, index) in stages" :key="stage.key" class="stage-item" :class="{ active: index === activeStageIndex, done: index < activeStageIndex, failed: currentAnalysis.status === 'failed' && index === activeStageIndex }">
                <span class="stage-marker">
                  <svg v-if="index < activeStageIndex" viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6" /></svg>
                  <span v-else>{{ String(index + 1).padStart(2, '0') }}</span>
                </span>
                <span>{{ stage.label }}</span>
                <span v-if="index === activeStageIndex && currentAnalysis.status !== 'failed'" class="stage-spinner"></span>
              </div>
            </div>
            <div v-if="currentAnalysis.error" class="inline-error">{{ currentAnalysis.error }}</div>
          </section>

          <section v-if="result" class="result-stack">
            <div class="result-header">
              <div>
                <p class="panel-kicker">DECISION BRIEF</p>
                <h2>当前决策建议</h2>
              </div>
              <div class="result-actions">
                <span class="source-badge" :class="{ mock: isMock }">{{ isMock ? '模拟数据' : '真实模型' }}</span>
                <a class="ghost-button link-button" :href="reportUrl()" download>
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m0 0 4-4m-4 4-4-4M5 20h14" /></svg>
                  导出 Markdown
                </a>
                <button class="ghost-button" type="button" :disabled="isAnalyzing" @click="startAnalysis(true)">
                  重新分析
                </button>
              </div>
            </div>

            <article class="recommendation-card">
              <div class="recommendation-accent"></div>
              <div class="recommendation-content">
                <div class="recommendation-title-row">
                  <div>
                    <span class="recommendation-label">RECOMMENDED ACTION</span>
                    <h3>{{ result.decision.recommended.title }}</h3>
                  </div>
                  <span class="action-type">{{ result.decision.recommended.action_type }}</span>
                </div>
                <p class="recommendation-reason">{{ result.decision.recommended.reason }}</p>
                <div class="execution-grid">
                  <div class="execution-block">
                    <span class="block-label">执行方式</span>
                    <ol>
                      <li v-for="step in result.decision.recommended.execution" :key="step">{{ step }}</li>
                    </ol>
                  </div>
                  <div class="execution-block basis-block">
                    <span class="block-label">判断依据</span>
                    <ul>
                      <li v-for="basis in result.decision.basis" :key="basis">{{ basis }}</li>
                    </ul>
                  </div>
                </div>
              </div>
            </article>

            <div class="result-grid">
              <article class="panel detail-panel">
                <div class="panel-heading compact">
                  <div><p class="panel-kicker">EVALUATION</p><h2>决策评估</h2></div>
                </div>
                <div class="metric-grid">
                  <div><span>生存风险</span><strong>{{ result.decision.recommended.survival_risk }}</strong></div>
                  <div><span>资源收益</span><strong>{{ result.decision.recommended.resource_gain }}</strong></div>
                  <div><span>团队收益</span><strong>{{ result.decision.recommended.team_gain }}</strong></div>
                  <div><span>执行可行性</span><strong>{{ result.decision.recommended.feasibility }}</strong></div>
                  <div><span>时间窗口</span><strong>{{ result.decision.recommended.time_window }}</strong></div>
                  <div><span>机会成本</span><strong>{{ result.decision.recommended.opportunity_cost }}</strong></div>
                </div>
                <div class="subsection">
                  <span class="block-label">风险与未知</span>
                  <ul class="plain-list">
                    <li v-for="risk in [...result.decision.risks, ...result.decision.unknowns]" :key="risk">{{ risk }}</li>
                  </ul>
                </div>
              </article>

              <article class="panel state-panel">
                <div class="panel-heading compact">
                  <div><p class="panel-kicker">OBSERVED STATE</p><h2>画面中确认的事实</h2></div>
                </div>
                <ul class="fact-list">
                  <li v-for="fact in [...result.game_state.observable_facts, ...result.game_state.map_facts, ...result.game_state.team_facts]" :key="fact">
                    <span class="fact-mark"></span>{{ fact }}
                  </li>
                </ul>
                <div class="unknown-box">
                  <span class="block-label">待确认信息</span>
                  <span v-for="unknown in result.game_state.unknowns" :key="unknown">{{ unknown }}</span>
                </div>
              </article>
            </div>

            <section class="panel evidence-panel">
              <div class="panel-heading compact">
                <div><p class="panel-kicker">EVIDENCE</p><h2>关键视频帧</h2></div>
                <span class="muted-label">{{ result.evidence_frames.length }} 帧 · 目标点及之前</span>
              </div>
              <div class="evidence-grid">
                <figure v-for="frame in result.evidence_frames" :key="frame.filename">
                  <img :src="`${api}/analysis/${currentAnalysis.id}/frames/${frame.filename}`" :alt="`${frame.label}，${formatSeconds(frame.timestamp_seconds)}`" loading="lazy" />
                  <figcaption><span>{{ formatSeconds(frame.timestamp_seconds) }}</span>{{ frame.label }}</figcaption>
                </figure>
              </div>
            </section>
          </section>
        </div>
      </section>

      <section class="panel history-panel">
        <div class="panel-heading compact">
          <div><p class="panel-kicker">RECENT REVIEWS</p><h2>历史分析</h2></div>
          <span class="muted-label">{{ history.length }} 条记录</span>
        </div>
        <div v-if="history.length" class="history-table-wrap">
          <table>
            <thead><tr><th>录像</th><th>时间点</th><th>英雄 / 分路</th><th>模式</th><th>来源</th><th>状态</th><th></th></tr></thead>
            <tbody>
              <tr v-for="item in history" :key="item.id">
                <td><strong>{{ item.filename }}</strong><small>{{ formatDate(item.created_at) }}</small></td>
                <td class="mono-cell">{{ formatSeconds(item.target_seconds) }}</td>
                <td>{{ item.player_hero || '未指定' }} <span class="table-muted">· {{ item.player_lane || '未指定' }}</span></td>
                <td>{{ item.mode === 'standard' ? '标准' : '快速' }}</td>
                <td><span class="table-source" :class="{ mock: item.source === '模拟数据' }">{{ item.source }}</span></td>
                <td><span class="table-status" :class="item.status">{{ item.status === 'completed' ? '已完成' : item.stage }}</span></td>
                <td><button class="text-button" type="button" @click="openHistory(item)">查看</button></td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else class="history-empty">
          完成第一次分析后，结果会出现在这里。
        </div>
      </section>
    </main>
  </div>
</template>
