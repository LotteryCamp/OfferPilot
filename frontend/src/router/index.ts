import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '../modules/auth/store'
import { loginLocation, safeReturnPath } from './auth-navigation'
import { isMatterId, matterPath } from './paths'

function notFoundLocation(path: string) {
  return { name: 'not-found', params: { pathMatch: path.slice(1).split('/') }, replace: true }
}

export const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    { path: '/', redirect: '/assistant' },
    {
      path: '/login',
      name: 'login',
      component: () => import('../modules/auth/AuthPage.vue'),
      props: { mode: 'login' },
      meta: { title: '登录', public: true },
    },
    {
      path: '/register',
      name: 'register',
      component: () => import('../modules/auth/AuthPage.vue'),
      props: { mode: 'register' },
      meta: { title: '注册', public: true },
    },
    {
      path: '/settings',
      name: 'settings',
      component: () => import('../modules/settings/SettingsPage.vue'),
      meta: { title: '设置', settings: true },
      redirect: (to) =>
        to.query.tab === 'runtime' ? { name: 'settings-model' } : { name: 'settings-profile' },
      children: [
        {
          path: 'profile',
          name: 'settings-profile',
          component: () => import('../modules/settings/ProfileSettings.vue'),
          meta: { title: '个人资料' },
        },
        {
          path: 'appearance',
          name: 'settings-appearance',
          component: () => import('../modules/settings/AppearanceSettings.vue'),
          meta: { title: '外观' },
        },
        {
          path: 'privacy',
          name: 'settings-privacy',
          component: () => import('../modules/settings/PrivacySettings.vue'),
          meta: { title: '隐私' },
        },
        {
          path: 'about',
          name: 'settings-about',
          component: () => import('../modules/settings/AboutSettings.vue'),
          meta: { title: '关于' },
        },
        {
          path: 'users',
          name: 'settings-users',
          component: () => import('../modules/admin/UsersPage.vue'),
          meta: { title: '用户管理', admin: true, settingsWide: true },
        },
        {
          path: 'model',
          name: 'settings-model',
          component: () => import('../modules/admin/AdminSettingsPage.vue'),
          props: { section: 'model' },
          meta: { title: '模型服务', admin: true, settingsWide: true },
        },
        {
          path: 'source-discovery',
          name: 'settings-source-discovery',
          component: () => import('../modules/admin/AdminSettingsPage.vue'),
          props: { section: 'source' },
          meta: { title: '搜索与抓取', admin: true, settingsWide: true },
        },
        {
          path: 'source-sites',
          name: 'settings-source-sites',
          component: () => import('../modules/admin/SourceSitesPage.vue'),
          meta: { title: '官方站点', admin: true, settingsWide: true },
        },
      ],
    },
    {
      path: '/account',
      redirect: '/settings',
    },
    {
      path: '/matters',
      name: 'matters',
      component: () => import('../modules/matters/MattersList.vue'),
      meta: { title: '事项工作台' },
    },
    {
      path: '/timeline',
      name: 'timeline',
      component: () => import('../modules/matters/TimelineOverview.vue'),
      meta: { title: '时间总览' },
    },
    {
      path: '/facts',
      name: 'facts',
      component: () => import('../modules/facts/FactsPage.vue'),
      meta: { title: '个人事实库' },
    },
    {
      path: '/assistant',
      name: 'assistant',
      component: () => import('../modules/assistant/AssistantPage.vue'),
      meta: { title: 'Pilot 助手' },
    },
    {
      path: '/admin/source-sites',
      redirect: '/settings/source-sites',
    },
    {
      path: '/admin/settings',
      redirect: { name: 'settings-model' },
    },
    {
      path: '/matters/new',
      name: 'matter-new',
      component: () => import('../modules/matters/MatterCreate.vue'),
      meta: { title: '新建工作区' },
    },
    {
      path: '/matters/:matterId',
      component: () => import('../modules/matters/MatterWorkspace.vue'),
      children: [
        {
          path: '',
          redirect: (to) =>
            isMatterId(to.params.matterId)
              ? matterPath(to.params.matterId)
              : notFoundLocation(to.path),
        },
        {
          path: 'overview',
          name: 'matter-overview',
          component: () => import('../modules/matters/MatterOverview.vue'),
          meta: { title: '事项概览' },
        },
        ...(['sources', 'plan', 'tasks', 'materials'] as const).map((section) => ({
          path: section,
          name: `matter-${section}`,
          component: () => import('../modules/matters/IntegratedModule.vue'),
          props: { section },
          meta: {
            title: {
              sources: '来源与条件',
              plan: '核查',
              tasks: '阶段与任务',
              materials: '材料写作台',
            }[section],
          },
        })),
      ],
    },
    {
      path: '/:pathMatch(.*)*',
      name: 'not-found',
      component: () => import('../app/NotFound.vue'),
      meta: { title: '页面未找到', public: true },
    },
  ],
  scrollBehavior: () => ({ top: 0 }),
})

router.beforeEach(async (to) => {
  if (to.name === 'not-found') return true
  if (to.params.matterId && !isMatterId(to.params.matterId)) {
    return notFoundLocation(to.path)
  }
  const auth = useAuthStore()
  await auth.ensureSession()
  if (to.meta.public) {
    if (auth.status === 'authenticated') return safeReturnPath(to.query.redirect)
    return true
  }
  if (auth.status === 'anonymous') {
    return loginLocation(to.fullPath, auth.problem?.code === 'authentication_required')
  }
  if (to.meta.admin && auth.user?.account_type !== 'admin') {
    if (to.meta.settings) return { name: 'settings-profile', replace: true }
    return { name: 'assistant', replace: true }
  }
  return true
})

export const SETTINGS_RETURN_KEY = 'offerpilot.settings.return'

router.afterEach((to) => {
  document.title = `${String(to.meta.title ?? '个人事项')} · OfferPilot`
  if (to.meta.settings || to.meta.public) return
  try {
    sessionStorage.setItem(SETTINGS_RETURN_KEY, to.fullPath)
  } catch {
    // 存储不可用时返回应用回到默认工作台。
  }
})
