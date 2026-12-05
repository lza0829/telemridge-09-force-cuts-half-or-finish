<template>
  <div>
    <div class="page-head">
      <div>
        <h1>水位读</h1>
        <p>当前缓冲深度相对软硬水位；急抛前后各读一次，深度差须解释所选先后。</p>
      </div>
      <div class="row">
        <label>端编号<input v-model.number="deviceId" type="number" min="0" placeholder="0=全脊" /></label>
        <button class="secondary" @click="load">刷新</button>
      </div>
    </div>
    <div class="hero-strip" v-if="w">
      <div class="stat"><b>{{ w.depth }}</b><span>当前深度</span></div>
      <div class="stat"><b>{{ w.soft_water }}</b><span>软水位</span></div>
      <div class="stat"><b>{{ w.hard_water }}</b><span>硬水位</span></div>
      <div class="stat"><b>{{ w.buffer_cap }}</b><span>缓冲上限</span></div>
    </div>
    <div class="panel" v-if="w">
      <p>
        软水位：
        <span class="tag" :class="w.over_soft ? 'warn' : 'ok'">{{ w.over_soft ? "已过" : "未过" }}</span>
        硬水位：
        <span class="tag" :class="w.over_hard ? 'bad' : 'ok'">{{ w.over_hard ? "已过" : "未过" }}</span>
        · 同拍收口听法：<span class="tag">{{ w.half_close_beat }}</span>
      </p>
      <p v-if="w.device_depth != null" class="msg">本端深度：{{ w.device_depth }}</p>
    </div>
    <div class="panel" v-if="w && w.last_drop">
      <p><strong>最近一次急抛的前后深度</strong></p>
      <p class="msg">
        #{{ w.last_drop.drop_id ?? w.last_drop.id }} · 听法 {{ w.last_drop.mode }} ·
        深前 {{ w.last_drop.depth_before }} → 深后 {{ w.last_drop.depth_after }}（差 {{ w.last_drop.depth_delta }}） ·
        本端 {{ w.last_drop.device_depth_before }} → {{ w.last_drop.device_depth_after }}（差 {{ w.last_drop.device_depth_delta }}） ·
        清空 {{ w.last_drop.dropped }} 条
      </p>
      <p class="msg">
        碰到半缓：{{ w.last_drop.touched_half }} · 打断 {{ w.last_drop.halfs_interrupted.length }} 笔 ·
        保护 {{ w.last_drop.halfs_protected.length }} 笔
      </p>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from "vue";
import { api } from "../api";
const w = ref(null);
const deviceId = ref(0);
async function load() {
  const q = deviceId.value > 0 ? `?device_id=${deviceId.value}` : "";
  w.value = await api.get(`/水位读${q}`);
}
onMounted(load);
</script>
