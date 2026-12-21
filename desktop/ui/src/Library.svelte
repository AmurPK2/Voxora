<script lang="ts">
  import AudioLines from '@lucide/svelte/icons/audio-lines';
  import Heart from '@lucide/svelte/icons/heart';
  import Search from '@lucide/svelte/icons/search';
  import X from '@lucide/svelte/icons/x';
  import type { Session } from './session.svelte';
  import Orb from './Orb.svelte';
  import Level from './Level.svelte';

  let { session, select, adjust }: {
    session: Session; select(id: string): void; adjust(intensity: number): boolean
  } = $props();
  const preferencesKey = 'voxora3.favorites';
  let query = $state('');
  let favoritesOnly = $state(false);
  let favorites = $state(loadFavorites());
  let current = $derived(session.active);
  let locked = $derived(!!session.busy || session.disconnected);
  // The initial selection stays within reach on compact displays. Preserve
  // engine order while browsing so live selection never shuffles the grid.
  const descriptions: Record<string, string> = {
    clean: 'Close to your own voice',
    radio: 'Walkie-talkie effect'
  };
  let ordered = $derived(session.effects.slice().sort((a, b) => Number(b.id === 'clean') - Number(a.id === 'clean')));
  let visible = $derived(ordered.filter(effect =>
    (!favoritesOnly || favorites.includes(effect.id)) &&
    [effect.name, effect.description, descriptions[effect.id]].join(' ').toLowerCase().includes(query.trim().toLowerCase())
  ));

  // Only presentation choices persist here. Never remember a live route or mic.
  function loadFavorites(): string[] {
    try {
      const items: unknown = JSON.parse(localStorage.getItem(preferencesKey) || '[]');
      if (Array.isArray(items)) return items.filter(item => typeof item === 'string');
    } catch { /* Local storage is optional. */ }
    return [];
  }
  function favorite(id: string) {
    favorites = favorites.includes(id) ? favorites.filter(f => f !== id) : [...favorites, id];
    try { localStorage.setItem(preferencesKey, JSON.stringify(favorites)); } catch { /* In-memory only. */ }
  }
</script>

<div class="library">
  <section class="voice" aria-label="Selected effect">
    <div class="illustration" aria-hidden="true">
      <svg viewBox="0 0 360 170" preserveAspectRatio="none" fill="none">
        {#each Array(52) as _, i}
          <path d={`M2 ${95+i*.27} C 73 ${100-i*3} 110 ${69+i*2.7} 190 87 S 298 ${8+i*2.75} 360 ${84+i*.4}`}
            opacity={.3 + i*.006} stroke-width=".72" stroke="currentColor" />
        {/each}
      </svg>
      {#if current}<Orb id={current.id} />{/if}
    </div>
    <div class="selection" aria-live="polite">
      <div class="eyebrow"><AudioLines size={16} /> DSP only · No AI</div>
      <h1 class={{ long: (current?.name.length ?? 0) > 12 }}>{current?.name ?? 'Voxora'}<span>.</span></h1>
      <p>{current ? descriptions[current.id] ?? current.description : 'Local voice processing'}</p>
    </div>
    {#if current?.id === 'bypass'}
      <p class="warning">Bypass leaves your voice unchanged.</p>
    {:else}
      <Level label="Intensity" value={session.controls.intensity} disabled={!current || locked}
        change={adjust} />
    {/if}
    {#if current?.id !== 'bypass' && session.controls.intensity < .2}
      <p class="warning">Your voice may sound unmodified at low intensity.</p>
    {/if}
  </section>

  <section class="effects" aria-label="Effect library">
    <div class="toolbar">
      <h2>Effects <small>{visible.length}</small></h2>
      <label class="search">
        <Search size={16} />
        <input type="search" aria-label="Search effects" placeholder="Search effects" bind:value={query} />
      </label>
      <button class={["icon glass", { highlight: favoritesOnly }]} aria-label="Show favorites only"
        title="Show favorites only" aria-pressed={favoritesOnly} onclick={() => favoritesOnly = !favoritesOnly}>
        <Heart size={17} fill={favoritesOnly ? 'currentColor' : 'none'} />
      </button>
    </div>
    <div class="list">
      {#each visible as effect (effect.id)}
        {const selected = $derived(effect.id === current?.id)}
        {const saved = $derived(favorites.includes(effect.id))}
        <div class={["tile", { selected }]}>
          <button class="choose" disabled={locked} aria-pressed={selected} title={descriptions[effect.id] ?? effect.description}
            aria-label={effect.name}
            onclick={() => select(effect.id)}>
            <Orb id={effect.id} />
            <span>{effect.name}{#if effect.id === 'radio'}<small>Walkie-talkie</small>{/if}</span>
          </button>
          <button class={["favorite icon", { saved }]} aria-pressed={saved}
            aria-label={'Favorite ' + effect.name} title={saved ? 'Remove from favorites' : 'Add to favorites'}
            onclick={() => favorite(effect.id)}>
            <Heart size={15} fill={saved ? 'currentColor' : 'none'} />
          </button>
        </div>
      {:else}
        {#if session.effects.length}
          <div class="empty">
            <p>{query ? 'No matching effects' : 'Tap the heart on an effect to save it here.'}</p>
            <button class="pill glass" onclick={() => { query = ''; favoritesOnly = false; }}>
              <X size={15} /> Clear filters
            </button>
          </div>
        {/if}
      {/each}
    </div>
  </section>
</div>

<style>
  .library, .effects { display: flex; flex-direction: column; min-height: 0; min-width: 0; }
  .library { gap: clamp(14px, 3.5vh, 32px); }
  .voice { position: relative; padding: 12px 0 0 6px; }
  .voice :global(.level) { position: relative; max-width: 58%; }
  .selection { position: relative; width: 64%; margin-bottom: 14px; }
  .eyebrow {
    display: flex; align-items: center; gap: 8px; font-size: 11px;
    letter-spacing: .125em; text-transform: uppercase; color: var(--burnt); font-weight: 700;
  }
  h1 {
    font-size: clamp(36px, 4.6vw, 60px); line-height: 1.04; letter-spacing: -.049em;
    font-weight: 590; margin: 6px 0; overflow-wrap: anywhere;
  }
  h1.long { font-size: clamp(25px, 3.45vw, 40px); }
  h1 span { color: var(--accent); }
  p { color: var(--secondary); font-size: 15px; }
  .warning { color: var(--burnt); font-size: 13px; }
  .illustration {
    position: absolute; width: 53%; height: 100%; right: 0; top: 0;
    display: grid; align-items: center; justify-items: center; pointer-events: none;
  }
  .illustration svg {
    width: 100%; height: 100%; color: var(--accent); position: absolute;
    mask-image: linear-gradient(90deg, transparent, #000 40%, #000 81%, transparent);
  }
  .illustration :global(.orb) {
    --diameter: clamp(86px, min(11vw, 17vh), 158px);
    margin-left: 23%; transform: rotate(-7deg);
    box-shadow: inset 1px 3px 4px white, inset -5px -7px 10px #fffa, 0 20px 20px -12px hsl(var(--h) 77% 48% / .34);
  }
  .effects { flex: 1; }
  .toolbar { display: flex; gap: 10px; align-items: center; margin: 0 4px 16px; }
  h2 { margin-right: auto; }
  h2 small { font-size: 13px; color: var(--secondary); letter-spacing: 0; font-weight: 500; }
  .search {
    display: flex; align-items: center; gap: 7px; color: var(--secondary);
    background: #ffffffae; height: 37px; padding: 0 12px; border-radius: 20px; border: 1px solid #30313614;
    width: clamp(145px, 19vw, 255px);
  }
  .search:focus-within { outline: 2px solid var(--focus); outline-offset: 2px; }
  .search input { width: 100%; min-width: 0; background: none; border: none; outline: none; font-size: 13px; }
  .list {
    flex: 1; overflow: auto; min-height: 0; padding: 5px 6px 6px; margin: -5px -2px 0;
    display: grid; gap: 11px; grid-template-columns: repeat(3, minmax(0,1fr)); align-content: start;
    --rows: 4;
    grid-auto-rows: clamp(58px, calc((100% + 11px) / var(--rows) - 11px), 84px);
    scroll-snap-type: y proximity; scroll-padding-top: 5px;
  }
  .tile {
    border-radius: 20px; display: flex; align-items: center; scroll-snap-align: start;
    background: linear-gradient(138deg, #ffffffe6, #ffffff7a);
    border: 1px solid #fffd; backdrop-filter: blur(22px);
    box-shadow: 0 3px 5px #282d4010, inset 0 1px 0 white; transition: 170ms ease;
  }
  .tile:hover { background-color: #ffffff96; transform: translateY(-1px); }
  .tile.selected { background-color: #ffdbc1; border-color: var(--accent); box-shadow: inset 0 0 0 1px var(--accent), 0 4px 9px #ff651c1a; }
  .choose {
    display: flex; align-self: stretch; gap: 10px; min-width: 0; flex: 1; padding: 6px 0 6px 13px;
    text-align: left; border-radius: 18px; line-height: 1.22; font-weight: 600; font-size: 15px;
    overflow-wrap: anywhere; justify-content: start;
  }
  .icon.favorite { color: #6f727b; width: 31px; height: 36px; }
  .choose small { display: block; font-weight: 450; font-size: 12px; margin-top: 1px; }
  .icon.saved, .icon.favorite:hover, .highlight { color: var(--burnt); }
  .empty { grid-column: 1/-1; display: grid; gap: 14px; justify-items: center; padding-top: 20px; }
  @media (min-height: 845px) { .list { --rows: 5; } }
  @media (min-height: 940px) { .list { --rows: 6; } }
  @media (min-height: 1030px) { .list { --rows: 7; } }
  @media (min-height: 1130px) { .list { --rows: 8; } }
  @media (max-height: 715px) { .list { --rows: 3; } }
  @media (max-width: 1190px) {
    .choose { gap: 8px; padding-left: 10px; font-size: 14px; }
  }
  @media (max-width: 1060px) {
    .list { grid-template-columns: repeat(2, minmax(0,1fr)); }
    .choose { --diameter: 30px; padding-left: 11px; font-size: 13px; }
  }
  @media (max-width: 910px) {
    .illustration :global(.orb) { margin-left: 33%; }
    .voice :global(.level), .selection { max-width: 68%; }
  }
  @media (max-height: 680px) {
    .voice { padding-top: 0; }
    .selection { margin-bottom: 6px; }
    h1 { font-size: 36px; }
    h1.long { font-size: 28px; }
    .toolbar { margin-bottom: 10px; }
    .library { gap: 12px; }
  }
</style>
