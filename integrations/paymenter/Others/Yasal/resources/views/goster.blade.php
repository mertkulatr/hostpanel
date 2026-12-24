<div class="container my-10 md:my-14">
    <div class="grid gap-8 lg:grid-cols-12">
        <aside class="lg:col-span-3 print:hidden">
            <nav class="hp-card flex flex-col gap-1 p-3 lg:sticky lg:top-24">
                <a href="{{ route('yasal.index') }}" wire:navigate class="px-3 py-2 text-xs font-bold uppercase tracking-wider text-base/50 hover:text-primary">Yasal bilgiler</a>
                @foreach ($digerleri as $d)
                <a href="{{ $d->url() }}" wire:navigate
                    class="rounded-lg px-3 py-2 text-sm transition {{ $d->id === $metin->id ? 'bg-primary/10 font-semibold text-primary' : 'text-base/70 hover:bg-background hover:text-primary' }}">{{ $d->baslik }}</a>
                @endforeach
            </nav>
        </aside>
        <article class="hp-card p-6 md:p-10 lg:col-span-9">
            @include('yasal::demo-notu')
            @if (!$metin->yayinda)
            <div class="mb-4 rounded-lg bg-warning/15 px-4 py-2 text-sm text-warning">Bu metin yayında değil; yalnızca yöneticiler görebilir.</div>
            @endif
            @if ($eski)
            <div class="mb-4 rounded-lg border border-primary/30 bg-primary/10 px-4 py-3 text-sm">
                Bu, metnin <strong>{{ $eski->surum }}. sürümüdür</strong> ({{ $eski->created_at?->translatedFormat('d M Y') }}).
                <a href="{{ $metin->url() }}" wire:navigate class="font-semibold text-primary underline">Güncel sürümü görüntüle</a>
            </div>
            @endif
            <div class="flex flex-wrap items-start justify-between gap-4 border-b border-neutral pb-5">
                <div>
                    <h1 class="text-2xl font-extrabold tracking-tight md:text-3xl">{{ $eski->baslik ?? $metin->baslik }}</h1>
                    <p class="mt-1 text-sm text-base/60">
                        Sürüm {{ $eski->surum ?? $metin->surum }} · Son güncelleme: {{ ($eski->created_at ?? $metin->updated_at)->translatedFormat('d M Y') }}
                    </p>
                </div>
                <button type="button" onclick="window.print()" class="inline-flex items-center gap-2 rounded-md border border-neutral px-3 py-2 text-sm font-semibold transition hover:border-primary hover:text-primary print:hidden">
                    <x-ri-printer-line class="size-4" /> Yazdır / PDF
                </button>
            </div>
            <div class="hp-prose hp-yasal prose prose-sm mt-6 max-w-none md:prose-base dark:prose-invert">
                {!! $html !!}
            </div>
        </article>
    </div>
</div>
