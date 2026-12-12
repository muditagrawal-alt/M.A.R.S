type MarsSpeechResult = { transcript: string }
type MarsSpeechEvent = { results: ArrayLike<ArrayLike<MarsSpeechResult>> }
type MarsSpeechApi = {
  lang: string
  interimResults: boolean
  onresult: ((event: MarsSpeechEvent) => void) | null
  onerror: (() => void) | null
  onend: (() => void) | null
  start: () => void
  stop: () => void
}

type MarsWindow = Window & {
  SpeechRecognition?: new () => MarsSpeechApi
  webkitSpeechRecognition?: new () => MarsSpeechApi
}
