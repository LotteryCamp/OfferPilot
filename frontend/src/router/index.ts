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
    { path: '/', redirect: '/matters' },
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
      meta: { title: '设置' },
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
      path: '/admin/source-sites',
      name: 'admin-source-sites',
      component: () => import('../modules/admin/SourceSitesPage.vue'),
      meta: { title: '官方站点', admin: true },
    },
    {
      path: '/admin/settings',
      redirect: { path: '/settings', query: { tab: 'runtime' } },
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
              plan: '计划',
              tasks: '个人任务',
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
  if (to.meta.admin && auth.user?.account_type !== 'admin')
    return { name: 'matters', replace: true }
  if (to.name === 'settings' && to.query.tab === 'runtime' && auth.user?.account_type !== 'admin')
    return { name: 'settings', replace: true }
  return true
})

router.afterEach((to) => {
  document.title = `${String(to.meta.title ?? '个人事项')} · OfferPilot`
})
