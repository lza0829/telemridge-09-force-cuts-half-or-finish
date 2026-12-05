<template>
  <div>
    <div class="page-head">
      <div>
        <h1>半缓途</h1>
        <p>半截入缓在途：可收口提交或回退。急抛打断时本笔须退回、失败或已收口，不得停在进行中。</p>
      </div>
      <div class="row">
        <label>端筛选<input v-model.number="filterId" type="number" min="0" placeholder="0=全部" /></label>
        <button class="secondary" @click="load">刷新</button>
      </div>
    </div>

    <div class="panel" v-if="mode">
      <p class="msg">
        当前同拍收口听法：<span class="tag" :class="mode === '急抛打断' ? 'bad' : 'ok'">{{ mode }}</span>
        此页只读展示，拨法在策略页。
      </p>
    </div>

    <div class="panel">
      <div class="row">
        <label>端编号<input v-model.number="deviceId" type="number" min="1" /></label>
        <label>载荷<input v-model="payload" /></label>
        <button @click="start">开始半缓</button>
      </div>
      <p class="msg" :class="{ err }">{{ msg }}</p>
    </div>

    <div class="panel">
      <table>
        <thead>
          <tr>
            <th>编号</th>
            <th>端</th>
            <th>载荷</th>
            <th>态</th>
            <th>本笔在缓</th>
            <th>序</th>
            <th>深度前→后</th>
            <th>同拍裁决</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="h in rows" :key="h.id">
            <td>{{ h.id }}</td>
            <td>{{ h.device_name }}</td>
            <td>{{ h.payload }}</td>
            <td>
              <span class="tag" :class="stateClass(h.status)">{{ h.status }}</span>
            </td>
            <td>
              <span class="tag" :class="h.in_buffer ? 'ok' : 'bad'">{{ h.in_buffer ? "在缓" : "不在缓" }}</span>
            </td>
            <td class="mono">{{ h.buffer_seq ?? "—" }}</td>
            <td class="mono">
              <template v-if="h.depth_before != null && h.depth_after != null">
                {{ h.depth_before }} → {{ h.depth_after }}（差 {{ h.depth_delta }}）
              </template>
              <template v-else>—</template>
            </td>
            <td>
              <span v-if="h.arbitration" class="tag" :class="h.arbitration === '急抛打断' ? 'bad' : 'ok'">
                {{ h.arbitration }}／{{ h.status === "已收口" ? "已收口" : h.status }}
              </span>
              <span v-else class="muted">—</span>
            </td>
            <td class="row" v-if="h.status === '进行中' && h.arbitration !== '急抛打断'">
              <button @click="finish(h.id, true)">收口提交</button>
              <button class="secondary" @click="finish(h.id, false)">回退</button>
            </td>
            <td v-else-if="h.status === '进行中' && h.arbitration === '急抛打断'">
              <span class="muted">已被急抛打断</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { api } from "../api";
const rows = ref([]);
const policy = ref({});
const deviceId = ref(1);
const payload = ref("半缓样");
const filterId = ref(0);
const msg = ref("");
const err = ref(false);

const mode = computed(() => policy.value.half_close_beat || "");

function stateClass(s) {
  if (s === "已收口") return "ok";
  if (s === "进行中") return "warn";
  if (s === "已退回" || s === "收口失败") return "bad";
  return "";
}

async function load() {
  policy.value = await api.get("/策略页");
  const q = filterId.value > 0 ? `?device_id=${filterId.value}` : "";
  rows.value = await api.get(`/半缓途${q}`);
}
async function start() {
  err.value = false;
  try {
    const r = await api.post("/半缓途/开始", { device_id: deviceId.value, payload: payload.value });
    msg.value = `半缓 #${r.half_id} 进行中`;
    await load();
  } catch (e) {
    err.value = true;
    msg.value = String(e.message || e);
  }
}
async function finish(id, commit) {
  err.value = false;
  try {
    const r = await api.post("/半缓途/收口", { half_id: id, commit });
    msg.value = commit
      ? r.half?.status === "已收口"
        ? `半缓 #${id} 已收口入缓，序 ${r.half.buffer_seq}`
        : `半缓 #${id} 收口失败：${r.admit?.reason ?? r.detail ?? ""}`
      : `半缓 #${id} 已回退`;
    await load();
  } catch (e) {
    err.value = true;
    msg.value = String(e.message || e);
  }
}
onMounted(load);
</script>
