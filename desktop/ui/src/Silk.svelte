<script lang="ts">
  import { onMount } from 'svelte';

  let scene: HTMLDivElement;
  const threads = Array.from({ length: 92 }, (_, i) => i / 91);

  onMount(() => {
    const motion = matchMedia('(prefers-reduced-motion: reduce)');
    let frame = 0;
    const move = ({ clientX: x, clientY: y }: PointerEvent) => {
      if (motion.matches || document.hidden || frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        scene.style.setProperty('--x', x + 'px');
        scene.style.setProperty('--y', y + 'px');
        scene.style.setProperty('--dx', (x / innerWidth - 0.5) * 14 + 'px');
        scene.style.setProperty('--dy', (y / innerHeight - 0.5) * 14 + 'px');
      });
    };
    window.addEventListener('pointermove', move, { passive: true });
    return () => {
      window.removeEventListener('pointermove', move);
      cancelAnimationFrame(frame);
    };
  });
</script>

<div class="silk" bind:this={scene} aria-hidden="true">
  <svg viewBox="0 0 1440 900" preserveAspectRatio="none" fill="none">
    <defs>
      <linearGradient id="warm" x1="0" x2="1" y1=".8" y2="0">
        <stop stop-color="#ffe3ca" stop-opacity="0" />
        <stop offset=".33" stop-color="#ffb18a" />
        <stop offset=".69" stop-color="#fc590c" />
        <stop offset=".91" stop-color="#ffac72" />
        <stop offset="1" stop-color="#ffe6cc" />
      </linearGradient>
      <linearGradient id="metal" x1="0" x2="1" y1=".2" y2=".6">
        <stop stop-color="#b0b8c7" />
        <stop offset=".31" stop-color="#fff" />
        <stop offset=".46" stop-color="#aab2c0" />
        <stop offset=".8" stop-color="#fff" />
        <stop offset="1" stop-color="#cfd4df" stop-opacity="0" />
      </linearGradient>
    </defs>
    <g stroke="url(#metal)" opacity=".4">
      {#each threads as p}
        <path d={`M-40 ${370+510*p} C245 ${950-120*p}, 456 ${670+290*p}, 758 ${801-130*p} S 1160 ${740-650*p}, 1490 ${450-510*p}`} />
      {/each}
    </g>
    <g stroke="url(#warm)" opacity=".62">
      {#each threads as p}
        <path d={`M-40 ${690-420*p} C245 ${700+100*p}, 631 ${920-360*p}, 862 ${442+162*p} S1193 ${138+140*p}, 1480 ${29+353*p}`} />
      {/each}
    </g>
    <g stroke="white" stroke-width="1.4" opacity=".68">
      {#each threads as p}
        <path d={`M-60 ${270+420*p} C310 ${640-420*p}, 566 ${730+230*p}, 857 ${560+136*p} S1280 ${141+400*p}, 1500 ${50+342*p}`} />
      {/each}
    </g>
  </svg>
</div>

<style>
  .silk {
    position: fixed; inset: 0; overflow: hidden; pointer-events: none;
    background:
      radial-gradient(ellipse at 87% 68%, #ffdbc1 2%, transparent 51%),
      radial-gradient(ellipse at 53% 6%, #fff 4%, transparent 59%),
      linear-gradient(127deg, #eaedf2, #f6f6f8 56%, #fff6f0);
  }
  svg {
    position: absolute; left: -12px; top: -12px; width: calc(100% + 24px); height: calc(100% + 24px);
    transform: translate(var(--dx, 0), var(--dy, 0)); transition: transform 240ms ease-out;
  }
  .silk::after {
    content: ''; position: absolute; width: 300px; height: 300px; top: -150px; left: -150px;
    background: radial-gradient(#fffc, transparent 70%);
    transform: translate(var(--x, -300px), var(--y, -300px)); transition: transform 160ms ease-out;
  }
  @media (prefers-reduced-motion: reduce) {
    svg { transform: none; }
    .silk::after { display: none; }
  }
</style>
