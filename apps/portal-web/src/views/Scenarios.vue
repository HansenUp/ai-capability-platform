<script setup lang="ts">
import {inject} from "vue";
import {getToken} from "../auth";
import {portalTokenKey} from "../runtime-session";
import BusinessScenarios from "../../../console-web/src/views/BusinessScenarios.vue";
const tokenProvider=inject(portalTokenKey,getToken);
</script>
<template><BusinessScenarios :portal-token-provider="tokenProvider" /></template>
