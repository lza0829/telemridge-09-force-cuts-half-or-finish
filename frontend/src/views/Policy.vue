<template>
  <div>
    <div class="page-head">
      <div>
        <h1>策略页</h1>
        <p>缓冲上限、软硬水位、补传窗秒、冻结总开关、同拍收口听法。</p>
      </div>
      <button class="secondary" @click="load">刷新</button>
    </div>
    <div class="panel" v-if="form">
      <div class="row">
        <label>缓冲上限<input v-model.number="form.buffer_cap" type="number" /></label>
        <label>软水位<input v-model.number="form.soft_water" type="number" /></label>
        <label>硬水位<input v-model.number="form.hard_water" type="number" /></label>
        <label>补传窗秒<input v-model.number="form.replay_window_sec" type="number" /></label>
        <label
          >冻结
          <select v-model="form.frozen">
            <option>否</option>
            <option>是</option>
          </select>
        </label>
        <label>
          同拍收口听法
          <select v-model="form.half_close_beat">
            <option>急抛打断</option>
            <option>半缓先完成</option>
          </select>
        </label>
        <button @click="save">保存策略</button>
      </div>
      <p class="msg hint">
        急抛打断：同拍的半缓未落缓即被打断，最终退回、失败，不入缓。<br />
        半缓先完成：已收口入缓的那一笔为保护项，急抛只清其他在缓与待补，不得清掉本笔。
      </p>
      <p class="msg" :class="{ err }">{{ msg }}</p>
    </div>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from "vue";
import { api } from "../api";
const form = reactive({});
const msg = ref("");
const err = ref(false);
async function load() {
  Object.assign(form, await api.get("/策略页"));
}
async function save() {
  err.value = false;
  try {
    Object.assign(
      form,
      await api.post("/策略页", {
        buffer_cap: form.buffer_cap,
        soft_water: form.soft_water,
        hard_water: form.hard_water,
        replay_window_sec: form.replay_window_sec,
        frozen: form.frozen,
        half_close_beat: form.half_close_beat,
      })
    );
    msg.value = "策略已保存";
  } catch (e) {
    err.value = true;
    msg.value = String(e.message || e);
  }
}
onMounted(load);
</script>
