<script setup lang="ts">
import workspaceMark from '../../assets/offerpilot-mark.png'
import AppIcon from '../../shared/ui/AppIcon.vue'
import { version } from '../../../package.json'

const projectLinks = [
  {
    title: 'GitHub 仓库',
    description: '源代码、问题与版本发布',
    href: 'https://github.com/LotteryCamp/OfferPilot',
    icon: 'github',
  },
] as const
</script>

<template>
  <section class="about-view business-module" aria-labelledby="about-title">
    <div class="about-layout">
      <div class="about-identity">
        <div class="about-brand">
          <img :src="workspaceMark" alt="" width="56" height="56" />
          <h1 id="about-title">OfferPilot</h1>
        </div>
        <span class="about-version">{{ version }}</span>
        <p class="about-tagline">你的大学事项领航员</p>
        <p class="about-summary">
          一个面向大学生的事务工作台，把分散的官方信息、个人条件与准备材料收在一处，持续跟进到办理完成。
        </p>
      </div>

      <div class="about-projects">
        <h2>项目</h2>
        <div class="about-project-grid">
          <a
            v-for="link in projectLinks"
            :key="link.href"
            class="about-project-card"
            :href="link.href"
            target="_blank"
            rel="noopener noreferrer"
          >
            <span class="about-project-head">
              <AppIcon class="about-project-icon" :name="link.icon" :size="26" />
              <AppIcon class="about-project-external" name="external" :size="18" />
            </span>
            <span class="about-project-text">
              <strong>{{ link.title }}</strong>
              <span>{{ link.description }}</span>
            </span>
          </a>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.about-view {
  min-width: 0;
}

.about-layout {
  display: grid;
  grid-template-columns: minmax(0, 280px) minmax(0, 1fr);
  align-items: stretch;
  gap: clamp(32px, 6vw, 72px);
}

.about-identity {
  display: grid;
  align-content: start;
  gap: var(--space-2);
  padding-right: clamp(24px, 4vw, 40px);
  border-right: 1px solid var(--page2-line);
}

.about-brand {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}

.about-brand img {
  width: 56px;
  height: 56px;
  object-fit: contain;
}

.about-brand h1 {
  margin: 0;
  font-family: var(--font-display);
  font-size: 1.75rem;
  font-weight: 600;
  line-height: 1.2;
}

.about-version {
  justify-self: start;
  padding: 2px 10px;
  border-radius: var(--radius-pill);
  background: var(--surface-muted);
  color: var(--page2-muted);
  font-family: var(--font-mono);
  font-size: var(--text-micro);
  line-height: 1.6;
}

.about-identity .about-tagline {
  margin: var(--space-4) 0 0;
  font-family: var(--font-display);
  font-size: var(--text-section);
  font-weight: 600;
  line-height: 1.45;
}

.about-identity .about-summary {
  margin: 0;
  color: var(--page2-muted);
  font-size: var(--text-body);
  line-height: 1.7;
}

.about-projects h2 {
  margin: 0 0 var(--space-4);
  color: var(--page2-muted);
  font-size: var(--text-label);
  font-weight: 600;
}

.about-project-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 340px));
  gap: var(--space-3);
}

.about-project-card {
  display: flex;
  min-height: 180px;
  flex-direction: column;
  justify-content: space-between;
  gap: var(--space-8);
  padding: var(--space-5);
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-panel);
  background: var(--surface);
  color: var(--page2-ink);
  text-decoration: none;
  transition:
    border-color var(--motion-fast) var(--ease-out),
    box-shadow var(--motion-fast) var(--ease-out),
    transform var(--motion-fast) var(--ease-out);
}

.about-project-card:hover {
  border-color: var(--iris);
  box-shadow: var(--shadow-raised);
  transform: translateY(-1px);
}

.about-project-card:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 2px;
}

.about-project-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
}

.about-project-icon {
  color: var(--page2-ink);
}

.about-project-external {
  color: var(--page2-muted);
}

.about-project-card:hover .about-project-external {
  color: var(--page2-brand);
}

.about-project-text {
  display: grid;
  gap: 4px;
}

.about-project-text strong {
  font-size: var(--text-body);
  font-weight: 600;
}

.about-project-text span {
  color: var(--page2-muted);
  font-size: var(--text-small);
  line-height: 1.5;
}

@media (max-width: 720px) {
  .about-layout {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-6);
  }

  .about-identity {
    padding-right: 0;
    padding-bottom: var(--space-6);
    border-right: 0;
    border-bottom: 1px solid var(--page2-line);
  }

  .about-project-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
