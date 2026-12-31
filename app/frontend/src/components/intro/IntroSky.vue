<script setup lang="ts">
// Keep the star field stable on re-render. Each layer is one path, moved as a whole.
function stars(count: number, offset: number) {
  return Array.from({ length: count }, (_, i) => {
    const n = i + offset;
    return `M${(n * 997) % 1440} ${(n * n * 89) % 719}h.1`;
  }).join('');
}
const dust = stars(230, 1);
const sparks = stars(64, 256);
</script>

<template>
  <div class="sky" aria-hidden="true" data-sky>
    <div class="light" />
    <svg
      class="stars"
      viewBox="0 0 1440 720"
      preserveAspectRatio="xMidYMid slice"
      stroke="white"
      stroke-linecap="round"
    >
      <path :d="dust" opacity=".37" />
      <path :d="sparks" opacity=".65" stroke-width="1.8" />
    </svg>
    <svg class="waves" viewBox="0 0 1440 540" preserveAspectRatio="none" fill="none">
      <defs>
        <linearGradient id="intro-sky-line">
          <stop stop-color="var(--brand-wave-blue)" />
          <stop offset=".17" stop-color="var(--brand-wave-cyan)" />
          <stop offset=".5" stop-color="var(--brand-wave-blue)" stop-opacity=".15" />
          <stop offset=".84" stop-color="var(--brand-wave-lilac)" />
          <stop offset="1" stop-color="var(--brand-wave-violet)" />
        </linearGradient>
      </defs>
      <g stroke="url(#intro-sky-line)" stroke-width=".8">
        <path
          v-for="i in 38"
          :key="i"
          :opacity="0.51 - i * 0.012"
          :d="`M-70 ${99 + i * 6} C185 ${80 + i * 9} 315 ${390 - i * 5} 708 ${353 + i * 2} S1260 ${88 + i * 8} 1510 ${136 - i * 2}`"
        />
        <path
          class="trail"
          pathLength="100"
          d="M-70 111 C185 98 315 380 708 357 S1260 104 1510 132"
        />
      </g>
      <g stroke="url(#intro-sky-line)" stroke-width=".7">
        <path
          v-for="i in 24"
          :key="i"
          :opacity="0.33 - i * 0.012"
          :d="`M-70 ${278 - i * 8} C280 ${120 + i * 8} 402 ${402 - i * 4} 735 361 S1180 ${160 - i * 5} 1510 ${290 + i * 6}`"
        />
        <path
          class="trail"
          pathLength="100"
          d="M-70 238 C280 160 402 382 735 361 S1180 135 1510 320"
        />
      </g>
    </svg>
  </div>
</template>

<style scoped>
.sky {
  --overlap: 22rem;
  --hero-end: calc(100% - var(--overlap));
  position: absolute;
  z-index: -1;
  inset: -6rem 0 calc(-1 * var(--overlap));
  overflow: hidden;
  pointer-events: none;
  background: var(--brand-sky);
  /* The sky starts 6rem above the hero. Fade over its final third. */
  mask-image: linear-gradient(
    black calc((var(--hero-end) - 6rem) * 2 / 3 + 6rem),
    rgb(0 0 0 / 32%) var(--hero-end),
    transparent calc(var(--hero-end) + 10rem)
  );
}
.light,
.stars,
.waves {
  position: absolute;
  width: 100%;
}
.light {
  inset: -10%;
  width: 120%;
  background: var(--brand-aurora);
  opacity: 0.8;
}
.stars {
  top: 7rem;
  height: 55%;
  mask-image: radial-gradient(ellipse 32% 39% at 50% 38%, transparent 40%, black);
}
.waves {
  bottom: var(--overlap);
  translate: 0 50%;
  height: 34rem;
}
.trail {
  stroke: white;
  stroke-dasharray: 0.1 1 1.9 22;
  stroke-linecap: round;
  stroke-width: 1.25;
  opacity: 0.58;
}
@media (width < 760px) {
  .light {
    opacity: 0.57;
  }
  .waves {
    opacity: 0.7;
    height: 21rem;
  }
}
@media (prefers-reduced-motion: no-preference) {
  [data-playing] .light {
    animation: drift 10s ease-in-out infinite alternate;
  }
  [data-playing] .stars {
    animation: shimmer 7s ease-in-out infinite alternate;
  }
  [data-playing] .waves g {
    transform-origin: center;
    animation: tide 8s ease-in-out infinite alternate;
  }
  [data-playing] .waves g + g {
    animation-duration: 11s;
    animation-direction: alternate-reverse;
  }
  [data-playing] .trail {
    animation: trail 18s linear infinite;
  }
  [data-playing] g + g .trail {
    animation-direction: reverse;
    animation-duration: 27s;
  }
}
@keyframes trail {
  to {
    stroke-dashoffset: -100;
  }
}
@keyframes tide {
  from {
    transform: translateY(-12px) rotate(-2deg);
  }
  to {
    transform: translateY(24px) scaleY(0.86) rotate(3deg);
  }
}
@keyframes drift {
  from {
    transform: translate(-4%, -3%);
  }
  to {
    transform: translate(6%, 2%) scale(1.12);
  }
}
@keyframes shimmer {
  to {
    opacity: 0.48;
    transform: translateY(-12px);
  }
}
</style>
