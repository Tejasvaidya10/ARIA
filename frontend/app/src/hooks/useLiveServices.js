import { useEffect, useState } from 'react'
import { servicesAnswer } from '@/lib/api'

const CHECK_EVERY_MS = 15000

/** True while the ingestion and LLM services answer. */
export function useLiveServices() {
  const [live, setLive] = useState(false)

  useEffect(() => {
    let mounted = true
    const check = async () => {
      const answer = await servicesAnswer()
      if (mounted) setLive(answer)
    }
    check()
    const timer = setInterval(check, CHECK_EVERY_MS)
    return () => {
      mounted = false
      clearInterval(timer)
    }
  }, [])

  return live
}
