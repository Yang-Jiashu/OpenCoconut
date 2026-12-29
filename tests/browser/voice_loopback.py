"""Real local WebRTC peers, generated audio, no physical device or API access."""
from pathlib import Path
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.voice import _valid_sdp


TRIAL = r"""async () => {
  const context = new AudioContext()
  await context.resume()
  function generatedAudio() {
    const output = context.createMediaStreamDestination()
    const source = context.createOscillator()
    source.connect(output)
    source.start()
    return output.stream
  }
  const input = generatedAudio(), remote = new RTCPeerConnection()
  Object.defineProperty(navigator,'mediaDevices',{value:{getUserMedia:async () => input}})
  const output = generatedAudio()
  remote.addTrack(output.getAudioTracks()[0], output)
  let result, answer, offer, ended
  const send = (channel, event) => channel.send(JSON.stringify(event))
  remote.ondatachannel = ({channel}) => {
    channel.onmessage = ({data}) => {
      const event = JSON.parse(data)
      if (event.type === 'session.update') {
        send(channel,{type:'session.updated',session:event.session})
        send(channel,{type:'response.created',response:{id:'r'}})
        send(channel,{type:'response.done',response:{id:'r',status:'completed',output:[
          {type:'function_call',name:'show_page',call_id:'1',arguments:'{"page":3}'}
        ]}})
      }
      if (event.item?.type === 'function_call_output') result = JSON.parse(event.item.output)
    }
  }
  const rtc = new VoiceRTC({
    tools:VoiceTools.tools, instructions:VoiceTools.instructions,
    async connect(sdp) {
      offer = sdp
      await remote.setRemoteDescription({sdp,type:'offer'})
      await remote.setLocalDescription(await remote.createAnswer())
      if (remote.iceGatheringState !== 'complete') await new Promise(resolve => {
        remote.onicegatheringstatechange = () => { if (remote.iceGatheringState === 'complete') resolve() }
        setTimeout(resolve,2000)
      })
      answer = remote.localDescription.sdp
      return {sdp:answer}
    },
    onTool:(name, args) => ({name, ...args}), onState() {}, onTranscript() {}, onEnd(msg) {ended = msg}
  })
  const inbound = async pc => Array.from((await pc.getStats()).values())
    .some(s => s.type === 'inbound-rtp' && s.kind === 'audio' && s.packetsReceived > 0)
  try {
    const timeout = new Promise((_,reject) => setTimeout(() => reject(Error('RTC timeout')),10000))
    if (!await Promise.race([rtc.start(),timeout])) throw Error(ended)
    for (let i=0; i<100; i++) {
      if (result && await inbound(remote) && await inbound(rtc.pc)) break
      await new Promise(resolve => setTimeout(resolve,50))
    }
    const audio = await inbound(remote) && await inbound(rtc.pc)
    rtc.stop()
    return {offer, answer, audio, result, ended, track:input.getAudioTracks()[0].readyState}
  } finally { rtc.stop(); remote.close(); await context.close() }
}"""


if __name__ == '__main__':
    with sync_playwright() as driver:
        browser = driver.chromium.launch(args=['--mute-audio', '--autoplay-policy=no-user-gesture-required'])
        page = browser.new_page()
        for module in ['voice-tools', 'voice-rtc']:
            page.add_script_tag(path=str(Path(__file__).resolve().parents[2]/'frontend/js'/(module+'.js')))
        data = page.evaluate(TRIAL)
        assert _valid_sdp(data['offer']) and _valid_sdp(data['answer'])
        assert data['result'] == {'name':'show_page', 'page':3}
        assert data['audio'] and data['track'] == 'ended' and not data['ended']
        print('Two-way audio packets, real browser SDP, editor tool round trip and teardown passed')
        browser.close()
