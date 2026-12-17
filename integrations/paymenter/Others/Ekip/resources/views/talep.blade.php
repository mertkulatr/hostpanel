@php use Paymenter\Extensions\Others\Ekip\Ekip; use Paymenter\Extensions\Others\Ekip\Models\Talep; @endphp
<x-filament-panels::page>
<div class="ek ek-grid2" wire:poll.15s.visible="yokla">
    <div class="ek-col" style="gap:14px;min-width:0">
        <div class="ek-row ek-wrap" style="gap:6px">
            <span class="ek-badge {{ Talep::DURUM_RENK[$t->durum] ?? '' }}">{{ Talep::DURUMLAR[$t->durum] ?? $t->durum }}</span>
            <span class="ek-badge {{ Talep::ONCELIK_RENK[$t->oncelik] ?? '' }}">Öncelik: {{ Talep::ONCELIKLER[$t->oncelik] ?? $t->oncelik }}</span>
            @foreach ($t->departmanlar as $d)<span class="ek-badge pri">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-building-2-line') }} {{ $d->ad }}</span>@endforeach
        </div>

        @if ($t->durum === 'cozuldu' && $t->cozum)
            <div class="ek-card" style="padding:12px 16px;border-color:color-mix(in oklab,var(--success-500) 45%,transparent);background:color-mix(in oklab,var(--success-500) 7%,var(--ek-bg))">
                <div class="ek-row ek-b" style="color:var(--ek-ok)">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-checkbox-circle-line') }} Çözüm / bilgi notu</div>
                <div class="ek-text" style="margin-top:4px">{{ Ekip::metin($t->cozum) }}</div>
            </div>
        @endif

        <div class="ek-tl">
            @foreach ($t->mesajlar as $m)
                @if ($m->tur === 'sistem')
                    <div class="ek-tm sys" wire:key="tm-{{ $m->id }}">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-history-line') }}<span>{{ $m->metin }} · {{ $m->created_at->translatedFormat('d M H:i') }}</span></div>
                @else
                    <div class="ek-tm" wire:key="tm-{{ $m->id }}">
                        @include('ekip::av', ['u' => $m->user])
                        <div class="ek-card b" style="{{ $m->user_id === $uid ? 'background:color-mix(in oklab,var(--primary-500) 6%,var(--ek-bg))' : '' }}">
                            <div class="ek-row ek-wrap" style="gap:6px;margin-bottom:4px">
                                <span class="ek-b">{{ $m->user?->name ?? 'Silinmiş kullanıcı' }}</span>
                                <span class="ek-xs ek-muted">{{ $m->user?->role?->name }}</span>
                                @if ($loop->first)<span class="ek-badge">Talebi açtı</span>@endif
                                <span class="ek-grow"></span>
                                <span class="ek-xs ek-muted" title="{{ $m->created_at->translatedFormat('d F Y H:i') }}">{{ $m->created_at->diffForHumans() }}</span>
                            </div>
                            @if ($m->metin)<div class="ek-text">{{ Ekip::metin($m->metin) }}</div>@endif
                            @if ($m->ekler->isNotEmpty())
                                <div style="margin-top:6px">@include('ekip::ekler', ['ekler' => $m->ekler, 'sinif' => 'ek-gal'])</div>
                            @endif
                        </div>
                    </div>
                @endif
            @endforeach
        </div>

        <form class="ek-card" style="padding:12px 14px" wire:submit="gonder"
            x-data x-on:dragover.prevent x-on:drop.prevent="$wire.uploadMultiple('yeniDosyalar', $event.dataTransfer.files)">
            <textarea class="ek-textarea" rows="4" wire:model="metin" placeholder="Yanıt yazın… (resim yapıştırabilir ya da sürükleyebilirsiniz)"
                x-on:paste="if ($event.clipboardData.files.length) { $event.preventDefault(); $wire.uploadMultiple('yeniDosyalar', $event.clipboardData.files) }"
                x-on:keydown.ctrl.enter="$wire.gonder()" x-on:keydown.meta.enter="$wire.gonder()"></textarea>
            @error('metin')<div class="ek-err">{{ $message }}</div>@enderror
            @if ($dosyalar)
                <div class="ek-thumbs" style="margin:8px 0 0">
                    @foreach ($dosyalar as $i => $f)
                        <div class="ek-thumb" wire:key="td-{{ $i }}-{{ $f->getFilename() }}" title="{{ $f->getClientOriginalName() }}">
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
            <div class="ek-row" style="justify-content:space-between;margin-top:8px">
                <span class="ek-row">
                    <label class="ek-ib" title="Dosya / resim ekle" style="margin:0">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-attachment-2') }}<input type="file" multiple wire:model="yeniDosyalar" style="display:none"></label>
                    <span wire:loading wire:target="yeniDosyalar" class="ek-small ek-muted" style="display:none">Yükleniyor…</span>
                    <span class="ek-xs ek-muted">Ctrl+Enter ile gönderin</span>
                </span>
                <button type="submit" class="ek-btn pri" wire:loading.attr="disabled" wire:target="gonder,yeniDosyalar">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-send-plane-2-line') }} Gönder</button>
            </div>
        </form>
    </div>

    <aside class="ek-col" style="gap:14px">
        <div class="ek-card" style="padding:12px 16px">
            <div class="ek-section-t">Bilgiler</div>
            <div class="ek-kv"><span class="ek-muted">Açan</span><span class="ek-b">{{ $t->olusturan?->name ?? '—' }}</span></div>
            <div class="ek-kv"><span class="ek-muted">Açılış</span><span>{{ $t->created_at->translatedFormat('d M Y H:i') }}</span></div>
            <div class="ek-kv"><span class="ek-muted">Son hareket</span><span>{{ $t->updated_at->diffForHumans() }}</span></div>
            @if ($t->cozuldu_at)<div class="ek-kv"><span class="ek-muted">Çözüldü</span><span>{{ $t->cozuldu_at->translatedFormat('d M Y H:i') }}</span></div>@endif
            @if ($t->ticket)
                <div class="ek-kv"><span class="ek-muted">Müşteri talebi</span><a class="ek-link ek-trunc" style="max-width:180px" href="{{ $ticketUrl }}">#{{ $t->ticket->id }} {{ $t->ticket->subject }}</a></div>
            @endif
        </div>
        <div class="ek-card" style="padding:12px 16px">
            <div class="ek-section-t">Departmanlar</div>
            @foreach ($t->departmanlar as $d)
                <div style="padding:4px 0">
                    <div class="ek-row ek-b ek-small">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-building-2-line', 'ek-muted') }} {{ $d->tam_ad }}</div>
                    <div class="ek-row ek-wrap" style="gap:4px;margin:6px 0 2px 22px">
                        @forelse ($d->uyeler as $u)
                            @include('ekip::av', ['u' => $u->user, 'cls' => 'sm'])
                        @empty
                            <span class="ek-xs ek-muted">Departmanda üye yok</span>
                        @endforelse
                    </div>
                </div>
            @endforeach
            <button type="button" class="ek-btn sm" style="margin-top:6px;width:100%" wire:click="mountAction('departmanlar')">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-arrow-left-right-line') }} Değiştir / ekle</button>
        </div>
        <div class="ek-card" style="padding:12px 16px">
            <div class="ek-section-t">Dahil edilen kişiler</div>
            @forelse ($t->kisiler as $k)
                <div class="ek-row" style="padding:3px 0">@include('ekip::av', ['u' => $k, 'cls' => 'sm'])<span class="ek-small">{{ $k->name }}</span></div>
            @empty
                <div class="ek-small ek-muted">Departman üyeleri dışında kimse eklenmedi.</div>
            @endforelse
            <button type="button" class="ek-btn sm" style="margin-top:8px;width:100%" wire:click="mountAction('kisiler')">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-user-add-line') }} Kişi ekle</button>
        </div>
    </aside>
</div>
@include('ekip::lightbox')
</x-filament-panels::page>
