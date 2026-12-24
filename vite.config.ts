import path from 'path';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// What the page is made of. The other folders hold four Python environments and the songs (220,000 files);
// watching them too took 2.4 GB of memory and kept the first page load waiting for more than half a minute.
const PAGE_FILES = /^(src|public|index\.html|\.env.*|[\w.-]+\.config\.[jt]s|tsconfig.*|package\.json)$/;

const outsideThePage = (file: string) => {
    const top = path.relative(__dirname, file).split(path.sep)[0];
    return top !== '' && !PAGE_FILES.test(top);
};

export default defineConfig(() => {
    return {
        server: {
            port: 3300,
            // Another port would load the page but every API call would be refused (CORS), so fail instead.
            strictPort: true,
            // This PC only: the page calls http://localhost:8100, so it never worked from another device.
            host: '127.0.0.1',
            watch: { ignored: outsideThePage },
        },
        // Without this, Vite looks through every folder for HTML pages when it starts.
        optimizeDeps: { entries: ['index.html'] },
        plugins: [react()],
        resolve: {
            alias: {
                '@': path.resolve(__dirname, 'src'),
            }
        }
    };
});
