import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/dist/index.css'
import './style.css'

import App from './App.vue'
import router from './router'
import { auth } from './auth'

const app = createApp(App)
app.use(ElementPlus, { locale: zhCn })
app.use(router)

window.addEventListener('hb:unauthorized', () => {
  auth.clearUser()
  if (router.currentRoute.value.name !== 'login') {
    router.replace({
      path: '/login',
      query: router.currentRoute.value.fullPath !== '/workspaces'
        ? { redirect: router.currentRoute.value.fullPath }
        : {},
    })
  }
})

app.mount('#app')
