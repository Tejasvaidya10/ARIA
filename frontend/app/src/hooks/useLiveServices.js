import { useEffect, useState } from 'react'
import { servicesAnswer } from '@/lib/api'

const CHECK_EVERY_MS = 15000

/** True while the ingestion and LLM services answer. One missed check is ignored, two in a row aren't. */
export function useLiveServices() {
  const [live, setLive] = useState(false)

  useEffect(() => {
    let mounted = true
    let misses = 0
    const check = async () => {
      const answer = await servicesAnswer()
      if (!mounted) return
      misses = answer ? 0 : misses + 1
      if (answer) setLive(true)
      else if (misses > 1) setLive(false)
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
