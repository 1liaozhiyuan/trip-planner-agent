import axios from 'axios'
import type { RouteInfo, TripFormData, TripPlan, TripPlanJobStatus, TripPlanResponse } from '@/types'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'

const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 600000, // 多智能体会串行调用多个服务,允许最多等待10分钟
  headers: {
    'Content-Type': 'application/json'
  }
})

// 请求拦截器
apiClient.interceptors.request.use(
  (config) => {
    console.log('发送请求:', config.method?.toUpperCase(), config.url)
    return config
  },
  (error) => {
    console.error('请求错误:', error)
    return Promise.reject(error)
  }
)

// 响应拦截器
apiClient.interceptors.response.use(
  (response) => {
    console.log('收到响应:', response.status, response.config.url)
    return response
  },
  (error) => {
    console.error('响应错误:', error.response?.status, error.message)
    return Promise.reject(error)
  }
)

/**
 * 生成旅行计划
 */
export async function generateTripPlan(formData: TripFormData): Promise<TripPlanResponse> {
  try {
    const response = await apiClient.post<TripPlanResponse>('/api/trip/plan', formData)
    return response.data
  } catch (error: any) {
    console.error('生成旅行计划失败:', error)
    throw new Error(error.response?.data?.detail || error.message || '生成旅行计划失败')
  }
}

export async function generateTripPlanWithProgress(
  formData: TripFormData,
  onProgress: (status: TripPlanJobStatus) => void
): Promise<TripPlanResponse> {
  const { data: job } = await apiClient.post<{ job_id: string }>('/api/trip/jobs', formData)
  const startedAt = Date.now()
  const timeoutMs = 10 * 60 * 1000
  let pollIntervalMs = 1200
  let previousProgress = -1
  let previousStatus = ''

  while (true) {
    const { data: status } = await apiClient.get<TripPlanJobStatus>(`/api/trip/jobs/${job.job_id}`)
    onProgress(status)
    if (status.status === 'completed' && status.data) {
      return { success: true, message: status.message, data: status.data }
    }
    if (status.status === 'failed') {
      throw new Error(status.error || status.message || '生成旅行计划失败')
    }
    if (Date.now() - startedAt > timeoutMs) {
      throw new Error('生成旅行计划超时，请稍后重试')
    }

    const changed = status.progress !== previousProgress || status.status !== previousStatus
    pollIntervalMs = changed ? 1200 : Math.min(Math.round(pollIntervalMs * 1.5), 5000)
    previousProgress = status.progress
    previousStatus = status.status
    await new Promise(resolve => setTimeout(resolve, pollIntervalMs))
  }
}

export async function replaceAttraction(
  plan: TripPlan,
  dayIndex: number,
  attractionIndex: number,
  reason: string
): Promise<TripPlan> {
  const { data } = await apiClient.post<{ data: TripPlan }>('/api/trip/replace-attraction', {
    plan,
    day_index: dayIndex,
    attraction_index: attractionIndex,
    reason
  })
  return data.data
}

export async function planRoute(
  originAddress: string,
  destinationAddress: string,
  city: string,
  routeType: string
): Promise<RouteInfo> {
  const { data } = await apiClient.post<{ data: RouteInfo }>('/api/map/route', {
    origin_address: originAddress,
    destination_address: destinationAddress,
    origin_city: city,
    destination_city: city,
    route_type: routeType
  })
  return data.data
}

export async function getAttractionPhoto(
  name: string,
  city: string,
  poiId = ''
): Promise<string | null> {
  const { data } = await apiClient.get<{ data: { photo_url?: string | null } }>('/api/poi/photo', {
    params: { name, city, poi_id: poiId }
  })
  return data.data.photo_url || null
}

/**
 * 健康检查
 */
export async function healthCheck(): Promise<any> {
  try {
    const response = await apiClient.get('/health')
    return response.data
  } catch (error: any) {
    console.error('健康检查失败:', error)
    throw new Error(error.message || '健康检查失败')
  }
}

export default apiClient
