<script setup lang="ts">
withDefaults(defineProps<{ size?: number }>(), { size: 36 })
</script>

<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 48 48"
    fill="none"
    xmlns="http://www.w3.org/2000/svg"
    aria-hidden="true"
  >
    <defs>
      <linearGradient id="hb-brand-a" x1="7" y1="3" x2="43" y2="45" gradientUnits="userSpaceOnUse">
        <stop stop-color="#4A98FF" />
        <stop offset="1" stop-color="#1659DD" />
      </linearGradient>
      <linearGradient id="hb-brand-b" x1="16" y1="11" x2="34" y2="38" gradientUnits="userSpaceOnUse">
        <stop stop-color="#FFFFFF" />
        <stop offset="1" stop-color="#DCEBFF" />
      </linearGradient>
    </defs>
    <rect x="2" y="2" width="44" height="44" rx="12" fill="url(#hb-brand-a)" />
    <path d="M10 12.5C10 10.57 11.57 9 13.5 9H34.5C36.43 9 38 10.57 38 12.5V35.5C38 37.43 36.43 39 34.5 39H13.5C11.57 39 10 37.43 10 35.5V12.5Z" fill="url(#hb-brand-b)" fill-opacity="0.96" />
    <rect x="14" y="14" width="6" height="20" rx="1.5" fill="#1F6FEB" />
    <rect x="22" y="14" width="12" height="5" rx="1.5" fill="#2E7FF2" />
    <rect x="22" y="21.5" width="12" height="5" rx="1.5" fill="#5BA1FF" />
    <rect x="22" y="29" width="8" height="5" rx="1.5" fill="#8CC0FF" />
    <circle cx="39" cy="10" r="3.5" fill="#82E5FF" stroke="#1761E4" stroke-width="2" />
  </svg>
</template>

