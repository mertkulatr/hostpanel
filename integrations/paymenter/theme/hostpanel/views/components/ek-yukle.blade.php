{{-- Destek talebi ek yükleme alanı: dosya türü ve boyutu seçilir seçilmez denetlenir, uygun olanlar yüklenir.
     Sunucu tarafında da ayrıca içerik denetimi yapılır (Yonetim eklentisi, Destek::denetle). --}}
@php($izinli = class_exists(\Paymenter\Extensions\Others\Yonetim\Destek::class) ? \Paymenter\Extensions\Others\Yonetim\Destek::uzantilar() : ['jpg', 'jpeg', 'png', 'gif', 'webp', 'pdf', 'txt'])
<label for="attachments" class="block text-sm font-medium text-primary-100 mt-3">{{ __('ticket.attachments') }}</label>
<div x-data="{
        drop: false, selectedFiles: [], progress: 0, uploading: false, hatalar: [],
        izinli: @js($izinli),
        sec(list) {
            const ok = [], bad = [];
            for (const f of Array.from(list || [])) {
                const ext = (f.name.includes('.') ? f.name.split('.').pop() : '').toLowerCase();
                if (!this.izinli.includes(ext)) bad.push('“' + f.name + '”: bu dosya türüne güvenlik nedeniyle izin verilmiyor.');
                else if (f.size > 10 * 1024 * 1024) bad.push('“' + f.name + '”: dosya 10 MB\'tan büyük olamaz.');
                else ok.push(f);
            }
            if (ok.length > 10) { bad.push('En fazla 10 dosya ekleyebilirsiniz.'); ok.length = 10; }
            this.hatalar = bad;
            this.$refs.fileInput.value = '';
            this.yukle(ok);
        },
        yukle(ok) {
            if (!ok.length) { this.selectedFiles = []; this.$wire.set('attachments', []); return; }
            this.uploading = true; this.progress = 0;
            this.$wire.uploadMultiple('attachments', ok,
                () => { this.uploading = false; this.selectedFiles = ok; },
                () => { this.uploading = false; this.selectedFiles = []; this.hatalar.push('Dosyalar yüklenemedi. Lütfen tekrar deneyin.'); },
                (e) => { this.progress = e.detail.progress; });
        },
        kaldir(f) { this.yukle(this.selectedFiles.filter(x => x !== f)); },
        init() { this.$watch('$wire.attachments', (v) => { if (!v || v.length == 0) this.selectedFiles = []; }); }
    }">
    <div class="flex justify-center rounded-lg bg-background-secondary border border-dashed px-4 sm:px-6 py-3 @error('attachments') border-red-500 @else border-neutral @enderror @error('attachments.*') border-red-500 @enderror"
        @dragover.prevent="drop = true" @dragleave.prevent="drop = false"
        @drop.prevent="drop = false; sec($event.dataTransfer.files)" :class="{ 'bg-background-secondary/50': drop }">
        <div x-show="uploading" class="w-full text-center">
            <div class="mb-2 text-sm font-medium text-primary-100">{{ __('ticket.uploading_files') }}... (<span x-text="progress"></span>%)</div>
            <div class="w-full bg-primary-600 rounded-lg h-3 mb-1">
                <div class="bg-success h-3 rounded-lg" :style="{ width: `${progress}%` }"></div>
            </div>
        </div>
        <div x-show="selectedFiles.length === 0 && !uploading" class="text-center">
            <div class="flex flex-wrap justify-center text-sm text-primary-100">
                <label for="attachments" class="relative cursor-pointer rounded-md font-semibold text-primary hover:text-primary/80">
                    <span>{{ __('ticket.upload_attachments') }}</span>
                </label>
                <p class="pl-1 text-base/80">{{ __('ticket.or_drag_and_drop') }}</p>
            </div>
            <p class="text-xs/5 text-base/50">{{ __('ticket.files_max') }}</p>
            <p class="text-xs/5 text-base/50">İzin verilen türler: {{ strtoupper(implode(', ', $izinli)) }}</p>
        </div>
        <div x-show="selectedFiles.length > 0 && !uploading" class="w-full text-center">
            <h4 class="text-sm font-semibold">{{ __('ticket.selected_files') }}:</h4>
            <div class="flex flex-wrap items-center justify-center gap-2 mt-1">
                <template x-for="file in selectedFiles" :key="file.name + file.size">
                    <div class="text-sm rounded-md bg-background border border-neutral flex items-center gap-2 px-2 py-0.5 max-w-full">
                        <span class="flex-1 truncate" x-text="file.name"></span>
                        <button type="button" class="text-red-500 hover:text-red-700 text-lg leading-none" title="Kaldır" @click="kaldir(file)">&times;</button>
                    </div>
                </template>
            </div>
            <label for="attachments" class="inline-block mt-2 text-xs font-semibold text-primary cursor-pointer hover:text-primary/80">Dosyaları değiştir</label>
        </div>
    </div>
    <input id="attachments" type="file" multiple class="sr-only" x-ref="fileInput"
        accept="{{ implode(',', array_map(fn ($e) => '.' . $e, $izinli)) }}"
        @change="sec($event.target.files)" />
    <template x-for="h in hatalar" :key="h">
        <p class="text-sm text-red-500 mt-1" x-text="h"></p>
    </template>
    @foreach (array_unique(array_merge($errors->get('attachments'), ...array_values($errors->get('attachments.*')))) as $m)
        <p class="text-sm text-red-500 mt-1">{{ $m }}</p>
    @endforeach
</div>
