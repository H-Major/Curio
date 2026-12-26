import { defineAsyncComponent } from 'vue';
import ContentSkeleton from './ContentSkeleton.vue';

export function isMarkdownFile(name: string) {
  return /\.(?:md|markdown)$/i.test(name);
}

export const MarkdownFilePreview = defineAsyncComponent({
  loader: () => import('./MarkdownFilePreview.vue'),
  loadingComponent: ContentSkeleton,
  delay: 180,
});
