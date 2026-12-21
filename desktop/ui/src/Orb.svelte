<script lang="ts">
  let { id }: { id: string } = $props();

  const hues: Record<string, number> = {
    bypass: 210, feminine: 338, bright: 38, deep: 222, monster: 277, robot: 176,
    clean: 23, radio: 188, echo: 195, chipmunk: 42, trump: 13, narrator: 161, conversational: 260,
    'radio-host': 8, 'soft-studio': 210, announcer: 30, telephone: 190, intercom: 228,
    'tiny-creature': 306, giant: 245, 'spectral-double': 173, vocoder: 320, 'space-pilot': 202,
    'ai:lina': 23, 'ai:maelle': 344, 'ai:skye': 258, 'ai:zoe': 204, 'ai:ida': 175, 'ai:mira': 36,
    'ai:ella': 231, 'ai:nora': 319, 'ai:hitsugi': 9, 'ai:kurage': 183, 'ai:ohoshi': 41,
    'ai:tsukuyomi': 256, 'ai:yomi': 331, 'ai:mahiro': 161, 'ai:shigure': 212, 'ai:yui': 284
  };
</script>

<span class={["orb", { plain: id === 'bypass' }]} aria-hidden="true" style:--h={hues[id] ?? 22}>
  <svg viewBox="0 0 100 100" fill="none" stroke="white">
    {#each Array(12) as _, i}
      <path d={`M-4 ${76+i} C 21 ${28+i*2.1} 65 ${73+i*.55} 104 ${7+i*2.5}`} opacity={0.7-i*0.047} stroke-width=".62" />
    {/each}
    <path fill="white" fill-opacity=".22" stroke="none" d="M0 73Q38 22 100 31V0H0Z" />
  </svg>
</span>

<style>
  .orb {
    display: inline-block; width: var(--diameter, 34px); aspect-ratio: 1; flex: none;
    border-radius: 50%; overflow: hidden; position: relative;
    box-shadow: inset 0 -1px 2px #fff8, inset 1px 1px 1.5px #fffa, 0 5px 7px -3px hsl(var(--h) 90% 34% / .38);
    background:
      radial-gradient(ellipse 23% 15% at 29% 16%, #fffe, transparent),
      radial-gradient(ellipse 59% 70% at 19% 18%, #ffffffc2, transparent),
      radial-gradient(circle at 64% 64%, transparent 32%, hsl(calc(var(--h) + 16) 95% 85% / .38) 58%, #fffb 84%),
      linear-gradient(150deg, hsl(calc(var(--h) + 23) 100% 80%), hsl(var(--h) 99% 57%) 50%, hsl(calc(var(--h) - 10) 93% 42%) 72%, hsl(var(--h) 100% 80%));
  }
  .plain { filter: saturate(.2); }
  svg { width: 100%; height: 100%; display: block; }
</style>
