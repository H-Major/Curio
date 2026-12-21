<template>
  <div class="brand-wave" aria-hidden="true">
    <svg
      class="absolute inset-0 size-full"
      viewBox="0 0 1440 640"
      preserveAspectRatio="none"
      fill="none"
    >
      <defs>
        <linearGradient id="spectrum">
          <stop stop-color="#5591ff" />
          <stop offset=".15" stop-color="#83e4ff" />
          <stop offset=".5" stop-color="#446aff" />
          <stop offset=".87" stop-color="#afa0ff" />
          <stop offset="1" stop-color="#985dff" />
        </linearGradient>
      </defs>
      <g stroke="url(#spectrum)" stroke-width="0.85">
        <path
          v-for="i in 52"
          :key="i"
          :opacity="0.53 - i * 0.009"
          :d="`M-10 ${80 + i * 5} C270 ${150 + i * 9} 285 ${590 - i * 5} 720 ${350 - i * 2} S1190 ${50 + i * 10} 1450 ${190 - i * 3}`"
        />
      </g>
    </svg>
  </div>
</template>

<style scoped>
.brand-wave {
  position: absolute;
  z-index: -1;
  inset: -4% 0;
  width: 100%;
  height: 108%;
  pointer-events: none;
}
.brand-wave::before {
  content: '';
  position: absolute;
  inset: 0;
  mask-image: linear-gradient(transparent, black 25%, black 80%, transparent);
  background:
    radial-gradient(ellipse 39% 49% at 17% 37%, #446bff80, transparent),
    radial-gradient(ellipse 40% 43% at 88% 35%, #7739e8a8, transparent),
    radial-gradient(ellipse 68% 50% at 50% 30%, #2740ad88, transparent);
}
</style>
