<script lang="ts">
  import AudioLines from '@lucide/svelte/icons/audio-lines';
  import Heart from '@lucide/svelte/icons/heart';
  import Search from '@lucide/svelte/icons/search';
  import X from '@lucide/svelte/icons/x';
  import FolderOpen from '@lucide/svelte/icons/folder-open';
  import Sparkles from '@lucide/svelte/icons/sparkles';
  import type { Session } from './session.svelte';
  import type { Effect, AiVoice } from './api';
  import Orb from './Orb.svelte';
  import Level from './Level.svelte';

  let { session, select, adjust, credits, openTest }: {
    session: Session; select(id: string): void; adjust(intensity: number): boolean; credits(): void; openTest(): void
  } = $props();
  const preferencesKey = 'voxora3.favorites';
  let query = $state('');
  let tab = $state<'effects' | 'ai' | null>(null);
  let browseAI = $derived(tab ? tab === 'ai' : session.ai);
  let group = $state('All');
  let list: HTMLDivElement;
  let leftTab: HTMLButtonElement;
  let rightTab: HTMLButtonElement;
  let groups = $derived(['All', ...new Set(session.catalog.voices.map(voice => voice.group))]);
  let notice = $derived(session.catalogError || session.catalog.message);
  let favoritesOnly = $state(false);
  let favorites = $state(loadFavorites());
  let current = $derived(session.active);
  let locked = $derived(!!session.busy || session.disconnected || session.locating || session.switching);
  // The initial selection stays within reach on compact displays. Preserve
  // engine order while browsing so live selection never shuffles the grid.
  const descriptions: Record<string, string> = {
    clean: 'Close to your own voice',
    radio: 'Walkie-talkie effect'
  };
  let ordered = $derived(session.effects.slice().sort((a, b) => Number(b.id === 'clean') - Number(a.id === 'clean')));
  function isAI(item: Effect): item is AiVoice { return 'bank' in item; }
  let library = $derived<Effect[]>(browseAI ? session.catalog.voices : ordered);
  let visible = $derived(library.filter(item => {
    if (favoritesOnly && !favorites.includes(item.id)) return false;
    if (isAI(item) && group !== 'All' && group !== item.group) return false;
    const terms = [item.name, item.description, descriptions[item.id]];
    if (isAI(item)) terms.push(item.group, item.bank);
    return terms.join(' ').toLowerCase().includes(query.trim().toLowerCase());
  }));

  function browse(ai: boolean) {
    tab = ai ? 'ai' : 'effects';
    query = '';
    group = 'All';
    list.scrollTop = 0;
  }
  function tabKey(event: KeyboardEvent) {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const ai = event.key === 'End' || (event.key !== 'Home' && !browseAI);
    browse(ai);
    (ai ? rightTab : leftTab).focus();
  }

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
  <section class="voice" aria-label="Selected voice">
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
      <div class="eyebrow">
        {#if session.ai}<Sparkles size={16} /> Local AI voice{:else}<AudioLines size={16} /> DSP effect · No AI{/if}
        {#if session.speaker?.available && session.route.input && (!session.running || session.preview)}
          <button class="measure" onclick={openTest}>Measure pitch</button>
        {/if}
      </div>
      <h1 class={{ long: (current?.name.length ?? 0) > 12 }}>{current?.name ?? (session.ai ? 'AI voice' : 'Voxora')}<span>.</span></h1>
      {#if session.switching}
        <p>Switching voice…</p>
      {:else if session.ai}
        <p>{session.speaker?.available
          ? session.speaker.group + ' · ' + (session.speaker.group === 'Anime' ? 'Personal use only' : session.speaker.description)
          : session.loadingCatalog ? 'Checking voice files…' : 'Voice unavailable. Choose another voice.'}</p>
      {:else}
        <p>{current ? descriptions[current.id] ?? current.description : 'Local voice processing'}</p>
      {/if}
    </div>
    {#if session.ai}
      <Level label="Your natural pitch" value={session.controls.inputHz ?? 125} min={75} max={300} hz
        disabled={locked || !session.speaker?.available} change={inputHz => session.change({inputHz})} />
      <Level label="Clarity" value={session.controls.intensity} disabled={locked || !session.speaker?.available}
        change={intensity => session.change({ intensity })} />
    {:else if current?.id === 'bypass'}
      <p class="warning">Bypass leaves your voice unchanged.</p>
    {:else}
      <Level label="Intensity" value={session.controls.intensity} disabled={!current || locked}
        change={adjust} />
    {/if}
    {#if !session.ai && current?.id !== 'bypass' && session.controls.intensity < .2}
      <p class="warning">Your voice may sound unmodified at low intensity.</p>
    {/if}
  </section>

  <section class="effects" aria-label="Voice library">
    <div class="toolbar">
      <div class="tabs glass" role="tablist" aria-label="Voice type">
        <button role="tab" id="effects" bind:this={leftTab} tabindex={browseAI ? -1 : 0} aria-selected={!browseAI}
          aria-controls="library-grid" aria-label="Effects" onclick={() => browse(false)} onkeydown={tabKey}>
          Effects <small>{session.effects.length}</small>
        </button>
        <button role="tab" id="ai" bind:this={rightTab} tabindex={browseAI ? 0 : -1} aria-selected={browseAI}
          aria-controls="library-grid" aria-label="AI voices" onclick={() => browse(true)} onkeydown={tabKey}>
          <Sparkles size={15} /> AI voices
          <small>{session.loadingCatalog ? '…' : session.availableVoices < session.catalog.voices.length
            ? session.availableVoices + '/' + session.catalog.voices.length : session.availableVoices}</small>
        </button>
      </div>
      <label class="search">
        <Search size={16} />
        <input type="search" aria-label={browseAI ? 'Search AI voices' : 'Search effects'} placeholder="Search" bind:value={query} />
      </label>
      <button class={["icon glass", { highlight: favoritesOnly }]} aria-label="Show favorites only"
        title="Show favorites only" aria-pressed={favoritesOnly} onclick={() => favoritesOnly = !favoritesOnly}>
        <Heart size={17} fill={favoritesOnly ? 'currentColor' : 'none'} />
      </button>
    </div>
    {#if browseAI}
      <div class="bank-actions">
        {#each groups as name}
          <button class="group" aria-pressed={group === name} onclick={() => { group = name; list.scrollTop = 0; }}>{name}</button>
        {/each}
        <button class="locate" disabled={session.running || locked || session.loadingCatalog || !session.snapshot}
          title={session.running ? 'Stop audio to choose a folder' : 'Choose your Voxora 2.4 folder'}
          onclick={() => session.loadCatalog(true)}><FolderOpen size={15}/>{session.locating ? 'Checking…' : 'Locate 2.4'}</button>
        <button class="terms" onclick={credits}>Credits &amp; terms</button>
      </div>
      {#if session.catalog.voices.length && (session.catalogError || (notice && session.availableVoices < session.catalog.voices.length))}
        <p class="notice" role="status" title={notice}>{notice}</p>
      {/if}
    {/if}
    <div bind:this={list} id="library-grid" class={['list', { voices: browseAI }]} role="tabpanel"
      aria-labelledby={browseAI ? 'ai' : 'effects'}>
      {#each visible as effect (effect.id)}
        {const selected = $derived(effect.id === current?.id)}
        {const saved = $derived(favorites.includes(effect.id))}
        {const ai = $derived(isAI(effect) ? effect : null)}
        <div class={["tile", { selected }]}>
          <button class="choose" disabled={locked || ai?.available === false} aria-pressed={selected}
            title={ai ? ai.description + ' · ' + ai.bank + ' · Speaker ' + ai.speaker + ' · ' + ai.targetHz + ' Hz' : descriptions[effect.id] ?? effect.description}
            aria-label={effect.name}
            onclick={() => select(effect.id)}>
            <Orb id={effect.id} />
            <span>{effect.name}
              {#if ai}
                <small>{ai.available ? ai.group : 'Unavailable'}</small>
              {:else if effect.id === 'radio'}<small>Walkie-talkie</small>{/if}
            </span>
          </button>
          <button class={["favorite icon", { saved }]} aria-pressed={saved}
            aria-label={'Favorite ' + effect.name} title={saved ? 'Remove from favorites' : 'Add to favorites'}
            onclick={() => favorite(effect.id)}>
            <Heart size={15} fill={saved ? 'currentColor' : 'none'} />
          </button>
        </div>
      {:else}
        {#if browseAI && !session.catalog.voices.length}
          <div class="empty">
            <p>{session.loadingCatalog ? 'Checking local AI voices…' : notice || 'Locate your Voxora 2.4 folder to use existing AI voices.'}</p>
          </div>
        {:else if session.effects.length}
          <div class="empty">
            <p>{query ? 'No matches found' : 'Tap the heart on a voice to save it here.'}</p>
            <button class="pill glass" onclick={() => { query = ''; favoritesOnly = false; group = 'All'; }}>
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
  .measure { background: #ffffffc7; border: 1px solid #fcb685b8; border-radius: 18px; font-size: 12px; font-weight: 550; padding: 3px 9px; }
  .measure:hover { background: #ffe4d0; }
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
  .tabs { display: flex; gap: 2px; padding: 3px; margin-right: auto; border-radius: 24px; flex-shrink: 0; }
  .tabs button { gap: 6px; padding: 8px 12px; color: var(--secondary); font-size: 14px; font-weight: 600; border-radius: 24px; }
  .tabs :global(svg) { color: var(--burnt); }
  .tabs small { font-weight: 500; color: inherit; }
  .tabs button[aria-selected="true"] { color: white; background: #22232a; box-shadow: 0 3px 6px #30313621; }
  .tabs button[aria-selected="true"] :global(svg) { color: #ffac72; }
  .tabs button:not([aria-selected="true"]):hover { background: #fff8; }
  .bank-actions { margin: -5px 5px 12px; display: flex; align-items: center; gap: 3px; }
  .bank-actions button { padding: 6px 10px; border-radius: 19px; font-size: 13px; color: var(--secondary); font-weight: 550; }
  .bank-actions .locate { margin-left: auto; gap: 6px; }
  .bank-actions .terms, .bank-actions .locate { color: var(--burnt); }
  .bank-actions button[aria-pressed="true"] { color: #8e3207; background: #ffe4d0; }
  .bank-actions button:hover:enabled { background-color: #ffffffc0; }
  .notice { font-size: 12px; color: var(--burnt); margin: -7px 5px 12px; white-space: nowrap; text-overflow: ellipsis; overflow: hidden; flex-shrink: 0; }
  .list.voices { grid-auto-rows: clamp(50px, calc((100% + 11px) / var(--voice-rows, 3) - 11px), 84px); }
  .search {
    display: flex; align-items: center; gap: 7px; color: var(--secondary);
    background: #ffffffae; height: 37px; padding: 0 12px; border-radius: 20px; border: 1px solid #30313614;
    width: clamp(110px, 19vw, 255px); min-width: 0;
  }
  .search:focus-within { outline: 2px solid var(--focus); outline-offset: 2px; }
  .search input { width: 100%; min-width: 0; background: none; border: none; outline: none; font-size: 13px; }
  .list {
    flex: 1; overflow: auto; min-height: 0; padding: 5px 6px 6px; margin: -5px -2px 0;
    display: grid; gap: 11px; grid-template-columns: repeat(3, minmax(0,1fr)); align-content: start;
    --rows: 4;
    grid-auto-rows: clamp(54px, calc((100% + 11px) / var(--rows) - 11px), 84px);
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
  @media (min-height: 845px) { .list { --rows: 5; --voice-rows: 4; } }
  @media (min-height: 940px) { .list { --rows: 6; --voice-rows: 5; } }
  @media (min-height: 1030px) { .list { --rows: 7; --voice-rows: 6; } }
  @media (min-height: 1130px) { .list { --rows: 8; --voice-rows: 7; } }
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
    .tabs button { font-size: 13px; gap: 4px; padding: 7px 9px; }
    .toolbar { gap: 7px; }
    .toolbar .icon { flex: none; }
    .bank-actions button { font-size: 12px; padding: 5px 7px; }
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
