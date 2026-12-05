<template>
  <div>
    <div class="page-head">
      <div>
        <h1>急抛钮</h1>
        <p>紧急清空在缓与待补，不作正常背压路径。按前先看同拍收口听法与预览。</p>
      </div>
      <button class="secondary" @click="loadAll">刷新</button>
    </div>

    <div class="panel" v-if="policy">
      <p class="msg">
        同拍收口听法：<span class="tag" :class="policy.half_close_beat === '急抛打断' ? 'bad' : 'ok'">
          {{ policy.half_close_beat }}
        </span>
        · 拨法在策略页。
      </p>
    </div>

    <div class="panel">
      <div class="row">
        <label>端编号<input v-model.number="deviceId" type="number" min="1" /></label>
        <button class="secondary" @click="loadPreview">看预览</button>
        <button class="danger" @click="drop" :disabled="busy">
          {{ busy ? "急抛中…" : "执行急抛" }}
        </button>
      </div>
      <p class="msg" :class="{ err }">{{ msg }}</p>

      <div v-if="preview" class="preview">
        <p>
          清空前深度 <b class="mono">{{ preview.depth_before }}</b>
          （本端 {{ preview.device_depth_before }}） · 预计清空
          <b class="mono">{{ preview.expected_dropped }}</b> 条 ·
          同拍半缓 {{ preview.halves.length }} 笔 ·
          碰到半缓：<span class="tag" :class="preview.touched_half === '是' ? 'warn' : ''">{{ preview.touched_half }}</span>
        </p>
        <table v-if="preview.halves.length">
          <thead>
            <tr><th>半缓</th><th>当前态</th><th>本笔序</th><th>本笔在缓</th><th>裁决</th></tr>
          </thead>
          <tbody>
            <tr v-for="h in preview.halves" :key="h.half_id">
              <td>#{{ h.half_id }}</td>
              <td>{{ h.status }}</td>
              <td class="mono">{{ h.buffer_seq ?? "—" }}</td>
              <td>{{ h.buffer_row_id ? "在缓" : "不在缓" }}</td>
              <td><span class="tag" :class="h.role === '打断' ? 'bad' : 'ok'">{{ h.role }}</span></td>
            </tr>
          </tbody>
        </table>
        <p class="msg" v-if="!preview.halves.length">
          本端此刻没有同拍半缓，急抛只清在缓与待补。
        </p>
      </div>
    </div>

    <div class="panel" v-if="last">
      <p><strong>本次急抛回执</strong></p>
      <p class="msg">
        听法 {{ last.mode }} · 深前 {{ last.depth_before }} → 深后 {{ last.depth_after }}（差 {{ last.depth_delta }}） ·
        清空 {{ last.dropped }} 条 · 碰到半缓 {{ last.touched_half }} · 确认 {{ last.confirmed ? "是" : "否" }}
      </p>
      <p class="msg">
        清空序：<span class="mono">{{ last.cleared_seqs.map((c) => c.seq).join("、") || "—" }}</span>
      </p>
      <p class="msg" v-if="last.halfs.length">
        半缓落点：
        <span
          v-for="h in last.halfs"
          :key="h.half_id"
          class="tag"
          :class="h.role === '打断' ? 'bad' : 'ok'"
          style="margin-right: 0.35rem"
        >
          #{{ h.half_id }} {{ h.status_after }}／{{ h.in_buffer ? "在缓" : "不在缓" }}／{{ h.role }}／本次
          {{ h.cleared === "是" ? `清掉序${h.cleared_seqs.join(",")}` : "未清本笔" }}
        </span>
      </p>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from "vue";
import { api } from "../api";
const deviceId = ref(1);
const msg = ref("");
const err = ref(false);
const preview = ref(null);
const last = ref(null);
const policy = ref(null);
const busy = ref(false);

async function loadPolicy() {
  policy.value = await api.get("/策略页");
}
async function loadPreview() {
  err.value = false;
  try {
    preview.value = await api.get(`/急抛钮/预览?device_id=${deviceId.value}`);
    msg.value = "预览已就绪";
  } catch (e) {
    err.value = true;
    msg.value = String(e.message || e);
    preview.value = null;
  }
}
async function drop() {
  err.value = false;
  busy.value = true;
  try {
    const token = preview.value?.token;
    const r = await api.post("/急抛钮", { device_id: deviceId.value, token });
    last.value = r;
    msg.value = `已确认清空 ${r.dropped} 条`;
    preview.value = null;
    await loadPolicy();
  } catch (e) {
    err.value = true;
    msg.value = String(e.message || e);
    last.value = null;
  } finally {
    busy.value = false;
  }
}
async function loadAll() {
  await loadPolicy();
  await loadPreview();
  const recs = await api.get(`/急抛钮/记录?device_id=${deviceId.value}`);
  last.value = recs[0] || null;
}
onMounted(loadAll);
</script>
