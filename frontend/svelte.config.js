import adapter from '@sveltejs/adapter-static';
import { vitePreprocess } from '@sveltejs/vite-plugin-svelte';

/** @type {import('@sveltejs/kit').Config} */
export default {
  preprocess: vitePreprocess(),
  kit: {
    // Single-page app. The Python package serves these files.
    adapter: adapter({
      pages: '../src/calmanage/static',
      assets: '../src/calmanage/static',
      fallback: 'index.html',
      strict: false
    })
  }
};
