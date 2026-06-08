import { createRouter, createWebHistory } from 'vue-router'
import HomeView from './views/HomeView.vue'

const SessionDetailView = () => import('./views/SessionDetailView.vue')
const SettingsLayout = () => import('./views/settings/SettingsLayout.vue')
const SettingsModels = () => import('./views/settings/SettingsModels.vue')
const SettingsKeys = () => import('./views/settings/SettingsKeys.vue')
const SettingsCouncil = () => import('./views/settings/SettingsCouncil.vue')
const SettingsPricing = () => import('./views/settings/SettingsPricing.vue')
const SettingsMemory = () => import('./views/settings/SettingsMemory.vue')
const SettingsSpend = () => import('./views/settings/SettingsSpend.vue')

export const router = createRouter({
  history: createWebHistory('/app/'),
  routes: [
    { path: '/', name: 'home', component: HomeView },
    { path: '/sessions/:id', name: 'session', component: SessionDetailView, props: true },
    {
      path: '/settings',
      component: SettingsLayout,
      children: [
        { path: '', redirect: '/settings/models' },
        { path: 'models', name: 'settings-models', component: SettingsModels },
        { path: 'keys', name: 'settings-keys', component: SettingsKeys },
        { path: 'council', name: 'settings-council', component: SettingsCouncil },
        { path: 'pricing', name: 'settings-pricing', component: SettingsPricing },
        { path: 'memory', name: 'settings-memory', component: SettingsMemory },
        { path: 'spend', name: 'settings-spend', component: SettingsSpend },
      ],
    },
  ],
  scrollBehavior(to, from, savedPosition) {
    if (savedPosition) return savedPosition
    return { top: 0 }
  },
})
