<script setup lang="ts">
import {computed,inject} from "vue";
import {demoContextKey} from "../demo-context";
import type {ExperienceProfile} from "../experience-catalog";
const props=defineProps<{to:string;profile?:ExperienceProfile}>(),demo=inject(demoContextKey,null);
const external=computed(()=>{
 const environment=demo?.environment.value;
 if(!props.profile||!environment||environment.expiresAt<=Date.now()||environment.profile===props.profile)return null;
 const origin=environment.links[props.profile];return origin?origin+props.to:null;
});
</script>
<template><a v-if="external" :href="external" rel="noreferrer"><slot /></a><router-link v-else :to="to"><slot /></router-link></template>
