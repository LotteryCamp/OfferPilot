<script setup lang="ts">
import FactAccessCard from '../analysis/FactAccessCard.vue'
import SettingsView from './SettingsView.vue'
</script>

<template>
  <SettingsView title="隐私" description="管理模型读取个人信息的授权。">
    <FactAccessCard />
  </SettingsView>
</template>
