@php use Paymenter\Extensions\Others\Ekip\Ekip; use Paymenter\Extensions\Others\Ekip\Models\Talep; use Paymenter\Extensions\Others\Ekip\Admin\Resources\TalepResource; @endphp
<div id="ozel-notlar" class="ek ek-card ek-notes">
    <div class="ek-row ek-wrap" style="margin-bottom:10px">
        {{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-lock-2-line', '', 'font-size:20px;color:var(--ek-warn)') }}
        <div class="ek-grow">
            <div class="ek-b" style="font-size:15px">Özel notlar <span class="ek-badge warning">Müşteri görmez</span></div>
            <div class="ek-xs ek-muted">Yalnızca personel görür. Süreç uzadığında ne yapıldığını, kimden ne beklendiğini buraya not edin.</div>
        </div>
        <a class="ek-btn sm" href="{{ TalepResource::getUrl('create') }}?ticket={{ $ticketId }}">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-question-answer-line') }} Departmana sor</a>
    </div>

    @if ($talepler->isNotEmpty())
        <div style="margin-bottom:12px">
            <div class="ek-section-t">Bu taleple ilgili iç talepler</div>
            @foreach ($talepler as $it)
                <a class="ek-row" style="text-decoration:none;padding:4px 0" href="{{ TalepResource::getUrl('view', ['record' => $it]) }}">
                    <span class="ek-badge {{ Talep::DURUM_RENK[$it->durum] ?? '' }}">{{ Talep::DURUMLAR[$it->durum] ?? '' }}</span>
                    <span class="ek-small ek-link ek-trunc ek-grow">#{{ $it->id }} {{ $it->konu }}</span>
                    <span class="ek-xs ek-muted">{{ $it->departmanlar->pluck('ad')->implode(', ') }}</span>
                </a>
            @endforeach
        </div>
    @endif

    <form wire:submit="ekle" class="ek-col" style="gap:8px;margin-bottom:12px"
        x-data x-on:dragover.prevent x-on:drop.prevent="$wire.uploadMultiple('yeniDosyalar', $event.dataTransfer.files)">
        <textarea class="ek-textarea" rows="3" wire:model="metin" placeholder="Özel not ekleyin (müşteri görmez)…"
            x-on:paste="if ($event.clipboardData.files.length) { $event.preventDefault(); $wire.uploadMultiple('yeniDosyalar', $event.clipboardData.files) }"
            x-on:keydown.ctrl.enter="$wire.ekle()"></textarea>
        @error('metin')<div class="ek-err">{{ $message }}</div>@enderror
        @if ($dosyalar)
            <div class="ek-thumbs" style="margin:0">
                @foreach ($dosyalar as $i => $f)
                    <div class="ek-thumb" wire:key="nd-{{ $i }}-{{ $f->getFilename() }}" title="{{ $f->getClientOriginalName() }}">
                        @php $onizle = null; @endphp
                        @if (str_starts_with((string) $f->getMimeType(), 'image/'))
                            @php rescue(function () use ($f, &$onizle) { $onizle = $f->temporaryUrl(); }, null, false); @endphp
                        @endif
                        @if ($onizle)<img src="{{ $onizle }}" alt="">@else {{ strtoupper($f->getClientOriginalExtension() ?: 'DOSYA') }} @endif
                        <button type="button" wire:click="dosyaKaldir({{ $i }})">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-close-line') }}</button>
                    </div>
                @endforeach
            </div>
        @endif
        @error('dosyalar')<div class="ek-err">{{ $message }}</div>@enderror
        <div class="ek-row" style="justify-content:space-between">
            <span class="ek-row">
                <label class="ek-ib" title="Dosya / resim ekle" style="margin:0">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-attachment-2') }}<input type="file" multiple wire:model="yeniDosyalar" style="display:none"></label>
                <span wire:loading wire:target="yeniDosyalar" class="ek-small ek-muted" style="display:none">Yükleniyor…</span>
            </span>
            <button type="submit" class="ek-btn pri sm" style="background:var(--warning-600);border-color:var(--warning-600)" wire:loading.attr="disabled" wire:target="ekle,yeniDosyalar">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-sticky-note-add-line') }} Not ekle</button>
        </div>
    </form>

    <div class="ek-col" style="gap:8px">
        @forelse ($notlar as $n)
            <div class="ek-note" wire:key="n-{{ $n->id }}">
                <div class="ek-row" style="margin-bottom:4px">
                    @include('ekip::av', ['u' => $n->user, 'cls' => 'sm'])
                    <span class="ek-small ek-b">{{ $n->user?->name ?? 'Silinmiş kullanıcı' }}</span>
                    <span class="ek-xs ek-muted" title="{{ $n->created_at->translatedFormat('d F Y H:i') }}">{{ $n->created_at->diffForHumans() }}{{ $n->updated_at->gt($n->created_at->addMinute()) ? ' · düzenlendi' : '' }}</span>
                    @if ($n->sabit)<span class="ek-badge warning">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-pushpin-2-fill') }} Sabit</span>@endif
                    <span class="ek-grow"></span>
                    <button type="button" class="ek-ib" style="width:28px;height:28px;font-size:15px" wire:click="sabitle({{ $n->id }})" title="{{ $n->sabit ? 'Sabitlemeyi kaldır' : 'Üste sabitle' }}">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon($n->sabit ? 'ri-pushpin-2-fill' : 'ri-pushpin-2-line') }}</button>
                    @if ($n->user_id === $uid)
                        <button type="button" class="ek-ib" style="width:28px;height:28px;font-size:15px" wire:click="duzenle({{ $n->id }})" title="Düzenle">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-edit-line') }}</button>
                    @endif
                    @if ($n->user_id === $uid || $silebilir)
                        <button type="button" class="ek-ib" style="width:28px;height:28px;font-size:15px" wire:click="sil({{ $n->id }})" wire:confirm="Not silinsin mi?" title="Sil">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-delete-bin-line') }}</button>
                    @endif
                </div>
                @if ($duzenleId === $n->id)
                    <form wire:submit="kaydet" class="ek-col" style="gap:6px">
                        <textarea class="ek-textarea" rows="3" wire:model="duzenMetin"></textarea>
                        <div class="ek-row" style="justify-content:flex-end"><button type="button" class="ek-btn sm" wire:click="$set('duzenleId', null)">Vazgeç</button><button class="ek-btn sm pri" type="submit">Kaydet</button></div>
                    </form>
                @else
                    @if ($n->metin)<div class="ek-text ek-small">{{ Ekip::metin($n->metin) }}</div>@endif
                @endif
                @if ($n->ekler->isNotEmpty())<div style="margin-top:6px">@include('ekip::ekler', ['ekler' => $n->ekler, 'sinif' => 'ek-gal'])</div>@endif
            </div>
        @empty
            <div class="ek-small ek-muted">Henüz özel not yok.</div>
        @endforelse
    </div>
    @include('ekip::lightbox')
</div>
