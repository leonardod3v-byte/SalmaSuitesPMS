import process from 'node:process';
import adapterNode from '@sveltejs/adapter-node';
import adapterVercel from '@sveltejs/adapter-vercel';
import { vitePreprocess } from '@sveltejs/vite-plugin-svelte';

// En Windows local `adapter-vercel` intenta crear symlinks y falla con EPERM
// si el sistema no permite symlinks (modo desarrollador desactivado).
// Vercel/Linux sigue usando adapter-vercel; en Windows local se usa adapter-node.
// Se puede forzar con DEPLOY_ADAPTER=vercel o DEPLOY_ADAPTER=node.
const deployAdapter = (process.env.DEPLOY_ADAPTER ?? '').trim().toLowerCase();
const usarAdapterNode =
	deployAdapter === 'node' ||
	(deployAdapter !== 'vercel' && process.platform === 'win32' && !process.env.VERCEL);

const adapter = usarAdapterNode ? adapterNode() : adapterVercel();

/** @type {import('@sveltejs/kit').Config} */
const config = {
	preprocess: vitePreprocess(),
	kit: {
		adapter,
		alias: {
			$components: 'src/lib/components',
			$stores: 'src/lib/stores',
			$utils: 'src/lib/utils'
		}
	}
};

export default config;
