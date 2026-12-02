<script setup lang="ts">
import { computed } from "vue";

import { upTime } from "../kdx";
import type { Area, PanelSpec, Status } from "../kdx";
import { store, t } from "../state";

// Home: what runs, how long, and the screens the person pinned (layout.favorites, the star in
// 'kdx ui' or 'kdx ui menu --favorite AREA/PANEL'). Pins to areas this app lacks are skipped.
const props = defineProps<{ module: string; panel: PanelSpec; status: Status | null; areas: Area[] }>();
const emit = defineEmits<{ go: [area: string, panel: string] }>();

const running = computed(() => props.status?.modules.by_state?.running ?? props.status?.modules.total ?? 0);
const favourites = computed(() =>
  (store.prefs.layout.favorites ?? []).flatMap((id) => {
    const [areaId, panelId] = id.split("/");
    const area = props.areas.find((item) => item.id === areaId);
    const panel = area?.panels.find((item) => item.id === panelId);
    return area && panel ? [{ id, area: area.id, panel: panel.id, title: `${area.title} · ${panel.title}` }] : [];
  }),
);
const modules = computed(() => props.areas.filter((area) => !area.builtin));
</script>

<template>
  <div class="tiles">
    <div class="tile"><strong>{{ running }}/{{ status?.modules.total ?? "-" }}</strong><span class="muted">{{ t("Modules running") }}</span></div>
    <div class="tile"><strong>{{ upTime(status?.app.uptime_seconds) || "-" }}</strong><span class="muted">{{ t("Up for") }}</span></div>
    <div class="tile"><strong>{{ status?.app.version ?? "-" }}</strong><span class="muted">{{ t("Version") }}</span></div>
  </div>
  <template v-if="favourites.length">
    <h2>{{ t("Favourites") }}</h2>
    <div class="links">
      <button v-for="item in favourites" :key="item.id" type="button" @click="emit('go', item.area, item.panel)">{{ item.title }}</button>
    </div>
  </template>
  <h2>{{ t("Areas") }}</h2>
  <div class="links">
    <button v-for="area in modules" :key="area.id" type="button" @click="emit('go', area.id, '')">{{ area.title }}</button>
  </div>
  <p v-if="!modules.length" class="muted">{{ t("No module declares a [ui] table yet. Add one to a kdx_module.toml.") }}</p>
</template>
