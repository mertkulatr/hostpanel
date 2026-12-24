<div class="container my-10 md:my-14">
    <div class="mx-auto max-w-4xl">
        @include('yasal::demo-notu')
        <h1 class="text-3xl font-extrabold tracking-tight md:text-4xl">Yasal bilgiler</h1>
        <p class="mt-2 text-base/70">Hizmetlerimizi kullanırken geçerli olan sözleşmeler, politikalar ve kişisel verilerin korunmasına ilişkin metinler.</p>
        <div class="mt-8 grid gap-4 sm:grid-cols-2">
            @forelse ($metinler as $m)
            <a href="{{ $m->url() }}" wire:navigate class="hp-card group flex flex-col gap-2 p-5 transition hover:border-primary/50">
                <span class="flex items-start gap-3">
                    <x-ri-file-text-line class="mt-0.5 size-6 shrink-0 text-primary" />
                    <span class="text-lg font-bold group-hover:text-primary">{{ $m->baslik }}</span>
                </span>
                @if ($m->ozet)
                <span class="text-sm text-base/70">{{ $m->ozet }}</span>
                @endif
                <span class="mt-auto pt-2 text-xs text-base/50">Güncelleme: {{ $m->updated_at->translatedFormat('d M Y') }} · Sürüm {{ $m->surum }}</span>
            </a>
            @empty
            <p class="text-base/60">Henüz yayımlanmış bir metin yok.</p>
            @endforelse
        </div>
    </div>
</div>
