@php use Paymenter\Extensions\Others\Ekip\Ekip; use Paymenter\Extensions\Others\Ekip\Models\Tepki; @endphp
<x-filament-panels::page>
<div class="ek ek-feed">
    <div class="ek-col" style="gap:16px;min-width:0">

        {{-- Paylaşım kutusu --}}
        <div class="ek-card" style="padding:14px 16px" x-data="{ ac: @entangle('yaziyor') }">
            <div class="ek-row" style="align-items:flex-start">
                @include('ekip::av', ['u' => auth()->user()])
                <div class="ek-grow">
                    <div x-show="!ac">
                        <button type="button" class="ek-input" style="text-align:left;color:var(--ek-muted);cursor:text" x-on:click="ac = true; $nextTick(() => $refs.m.focus())">Bir duyuru ya da bilgi paylaşın…</button>
                    </div>
                    <form x-show="ac" x-cloak class="ek-col" style="gap:10px" wire:submit="paylas"
                        x-on:dragover.prevent x-on:drop.prevent="$wire.uploadMultiple('yeniDosyalar', $event.dataTransfer.files)">
                        <input class="ek-input" type="text" wire:model="yeni.baslik" maxlength="150" placeholder="Başlık (isteğe bağlı)">
                        <textarea x-ref="m" class="ek-textarea" rows="4" wire:model="yeni.metin" placeholder="Ne paylaşmak istiyorsunuz? (Resim yapıştırabilir ya da sürükleyebilirsiniz)"
                            x-on:paste="if ($event.clipboardData.files.length) { $event.preventDefault(); $wire.uploadMultiple('yeniDosyalar', $event.clipboardData.files) }"></textarea>
                        @error('yeni.metin')<div class="ek-err">{{ $message }}</div>@enderror
                        @if ($dosyalar)
                            <div class="ek-thumbs" style="margin:0">
                                @foreach ($dosyalar as $i => $f)
                                    <div class="ek-thumb" wire:key="ad-{{ $i }}-{{ $f->getFilename() }}" title="{{ $f->getClientOriginalName() }}">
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
                        <div>
                            <div class="ek-label">Kimler görsün?</div>
                            <div class="ek-chips">
                                @if ($herkese)
                                    <button type="button" class="ek-chip {{ empty($yeni['hedef']) ? 'on' : '' }}" wire:click="$set('yeni.hedef', [])">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-earth-line') }} Herkes</button>
                                @endif
                                @foreach ($hedefler as $id => $ad)
                                    <label class="ek-chip {{ in_array((string) $id, array_map('strval', $yeni['hedef'])) ? 'on' : '' }}" wire:key="h-{{ $id }}">
                                        <input type="checkbox" value="{{ $id }}" wire:model.live="yeni.hedef" style="display:none">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-building-2-line') }} {{ $ad }}
                                    </label>
                                @endforeach
                                @if (!$herkese && !$hedefler)
                                    <span class="ek-small ek-muted">Paylaşım için bir departmana üye olmanız gerekir.</span>
                                @endif
                            </div>
                            <div class="ek-xs ek-muted" style="margin-top:4px">Departman seçilirse alt departmanlarındaki kişiler de görür.</div>
                            @error('yeni.hedef')<div class="ek-err">{{ $message }}</div>@enderror
                        </div>
                        <div class="ek-row ek-wrap" style="justify-content:space-between">
                            <div class="ek-row ek-wrap" style="gap:14px">
                                <label class="ek-ib" title="Dosya / resim ekle" style="margin:0">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-attachment-2') }}
                                    <input type="file" multiple wire:model="yeniDosyalar" style="display:none"></label>
                                @if ($onemliYetki)
                                    <label class="ek-row ek-small" style="gap:6px;cursor:pointer"><input type="checkbox" wire:model="yeni.onemli" style="accent-color:var(--danger-600)"> Önemli</label>
                                @endif
                                @if ($herkese)
                                    <label class="ek-row ek-small" style="gap:6px;cursor:pointer"><input type="checkbox" wire:model="yeni.sabit" style="accent-color:var(--primary-600)"> En üste sabitle</label>
                                @endif
                                <span wire:loading wire:target="yeniDosyalar" class="ek-small ek-muted" style="display:none">Yükleniyor…</span>
                            </div>
                            <div class="ek-row">
                                <button type="button" class="ek-btn" x-on:click="ac = false">Vazgeç</button>
                                <button type="submit" class="ek-btn pri" wire:loading.attr="disabled" wire:target="paylas,yeniDosyalar">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-send-plane-2-line') }} Paylaş</button>
                            </div>
                        </div>
                    </form>
                </div>
            </div>
        </div>

        {{-- Filtre --}}
        <div class="ek-chips">
            <button type="button" class="ek-chip {{ !$filtreDep && !$sadeceOnemli ? 'on' : '' }}" wire:click="$set('filtreDep', null); $set('sadeceOnemli', false)">Tümü</button>
            <button type="button" class="ek-chip {{ $sadeceOnemli ? 'on' : '' }}" wire:click="$toggle('sadeceOnemli')">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-error-warning-line') }} Önemli</button>
            @foreach ($departmanlar as $id => $ad)
                <button type="button" class="ek-chip {{ $filtreDep === $id ? 'on' : '' }}" wire:click="$set('filtreDep', {{ $filtreDep === $id ? 'null' : $id }})">{{ $ad }}</button>
            @endforeach
        </div>

        {{-- Gönderiler --}}
        @forelse ($gonderiler as $g)
            @php $tep = Tepki::ozet($g->tepkiler, $uid); @endphp
            @php $begendim = $tep['👍']['ben'] ?? false; @endphp
            <article id="g-{{ $g->id }}" wire:key="g-{{ $g->id }}" class="ek-card ek-post {{ $g->sabit ? 'pin' : '' }} {{ $g->onemli ? 'imp' : '' }}">
                <div class="ek-row" style="align-items:flex-start">
                    @include('ekip::av', ['u' => $g->user])
                    <div class="ek-grow">
                        <div class="ek-row ek-wrap" style="gap:6px">
                            <span class="ek-b">{{ $g->user?->name ?? 'Silinmiş kullanıcı' }}</span>
                            {{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-arrow-right-s-line', 'ek-muted') }}
                            @forelse ($g->departmanlar as $d)
                                <span class="ek-badge pri">{{ $d->ad }}</span>
                            @empty
                                <span class="ek-badge">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-earth-line') }} Herkes</span>
                            @endforelse
                            @if ($g->sabit)<span class="ek-badge warning">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-pushpin-2-fill') }} Sabit</span>@endif
                            @if ($g->onemli)<span class="ek-badge danger">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-error-warning-fill') }} Önemli</span>@endif
                        </div>
                        <div class="ek-xs ek-muted" title="{{ $g->created_at->translatedFormat('d F Y H:i') }}">{{ $g->user?->role?->name }} · {{ $g->created_at->diffForHumans() }}{{ $g->updated_at->gt($g->created_at->addMinute()) ? ' · düzenlendi' : '' }}</div>
                    </div>
                    @if ($g->duzenleyebilir($uid) || $yonetici)
                        <x-filament::dropdown placement="bottom-end">
                            <x-slot name="trigger"><button type="button" class="ek-ib">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-more-2-fill') }}</button></x-slot>
                            <x-filament::dropdown.list>
                                @if ($g->duzenleyebilir($uid))
                                    <x-filament::dropdown.list.item icon="heroicon-o-pencil-square" wire:click="duzenleAc({{ $g->id }})">Düzenle</x-filament::dropdown.list.item>
                                @endif
                                @if ($yonetici)
                                    <x-filament::dropdown.list.item icon="heroicon-o-bookmark" wire:click="sabitle({{ $g->id }})">{{ $g->sabit ? 'Sabitlemeyi kaldır' : 'En üste sabitle' }}</x-filament::dropdown.list.item>
                                @endif
                                @if ($g->duzenleyebilir($uid))
                                    <x-filament::dropdown.list.item icon="heroicon-o-trash" color="danger" wire:click="sil({{ $g->id }})" wire:confirm="Gönderi ve yorumları silinsin mi?">Sil</x-filament::dropdown.list.item>
                                @endif
                            </x-filament::dropdown.list>
                        </x-filament::dropdown>
                    @endif
                </div>

                @if ($duzenleId === $g->id)
                    <form class="ek-col" style="gap:8px;margin-top:12px" wire:submit="duzenleKaydet">
                        <input class="ek-input" type="text" wire:model="duzen.baslik" placeholder="Başlık">
                        <textarea class="ek-textarea" rows="5" wire:model="duzen.metin"></textarea>
                        <div class="ek-row" style="justify-content:flex-end">
                            <button type="button" class="ek-btn sm" wire:click="$set('duzenleId', null)">Vazgeç</button>
                            <button type="submit" class="ek-btn sm pri">Kaydet</button>
                        </div>
                    </form>
                @else
                    @if ($g->baslik)<h3>{{ $g->baslik }}</h3>@endif
                    @if ($g->metin)<div class="ek-text" style="margin-top:{{ $g->baslik ? '0' : '10px' }}">{{ Ekip::metin($g->metin) }}</div>@endif
                @endif
                @if ($g->ekler->isNotEmpty())
                    <div style="margin-top:8px">@include('ekip::ekler', ['ekler' => $g->ekler, 'sinif' => 'ek-gal'])</div>
                @endif

                @if ($tep)
                    <div class="ek-row ek-small ek-muted" style="margin-top:10px;gap:10px">
                        @foreach ($tep as $emo => $t)<span title="{{ $t['kisiler'] }}">{{ $emo }} {{ $t['sayi'] }}</span>@endforeach
                        <span class="ek-grow"></span>
                        @if ($g->yorumlar->isNotEmpty())<span>{{ $g->yorumlar->count() }} yorum</span>@endif
                    </div>
                @endif

                <div class="ek-actions">
                    <button type="button" class="ek-act {{ $begendim ? 'on' : '' }}" wire:click="begen({{ $g->id }})">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon($begendim ? 'ri-thumb-up-fill' : 'ri-thumb-up-line') }} Beğen</button>
                    @foreach (['❤️', '🎉', '😮'] as $emo)
                        <button type="button" class="ek-act {{ ($tep[$emo]['ben'] ?? false) ? 'on' : '' }}" title="Tepki ver" wire:click="begen({{ $g->id }}, '{{ $emo }}')">{{ $emo }}</button>
                    @endforeach
                    <button type="button" class="ek-act" x-on:click="$wire.set('acik.{{ $g->id }}', true); $nextTick(() => document.getElementById('y-{{ $g->id }}')?.focus())">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-chat-3-line') }} Yorum yap</button>
                </div>

                @php $yorumlar = $g->yorumlar; @endphp
                @php $hepsi = ($acik[$g->id] ?? false) || $yorumlar->count() <= 2; @endphp
                @if ($yorumlar->isNotEmpty() || ($acik[$g->id] ?? false))
                    <div style="margin-top:4px">
                        @if (!$hepsi)
                            <button type="button" class="ek-act" wire:click="$set('acik.{{ $g->id }}', true)">Önceki {{ $yorumlar->count() - 2 }} yorumu göster</button>
                        @endif
                        @foreach ($hepsi ? $yorumlar : $yorumlar->slice(-2) as $y)
                            @php $yt = Tepki::ozet($y->tepkiler, $uid); @endphp
                            <div class="ek-cmt" wire:key="y-{{ $y->id }}">
                                @include('ekip::av', ['u' => $y->user, 'cls' => 'sm'])
                                <div style="min-width:0">
                                    <div class="b"><div class="ek-small ek-b">{{ $y->user?->name }}</div><div class="ek-text">{{ Ekip::metin($y->metin) }}</div></div>
                                    <div class="ek-row ek-xs ek-muted" style="gap:10px;padding:2px 10px">
                                        <span>{{ $y->created_at->diffForHumans() }}</span>
                                        <a href="#" class="{{ ($yt['👍']['ben'] ?? false) ? 'ek-link' : '' }}" wire:click.prevent="yorumBegen({{ $y->id }})">Beğen{{ isset($yt['👍']) ? ' · ' . $yt['👍']['sayi'] : '' }}</a>
                                        @if ($y->user_id === $uid || $yonetici)<a href="#" wire:click.prevent="yorumSil({{ $y->id }})" wire:confirm="Yorum silinsin mi?">Sil</a>@endif
                                    </div>
                                </div>
                            </div>
                        @endforeach
                        <form class="ek-cmt" wire:submit="yorumYap({{ $g->id }})">
                            @include('ekip::av', ['u' => auth()->user(), 'cls' => 'sm'])
                            <input id="y-{{ $g->id }}" class="ek-input" style="border-radius:999px;padding:6px 14px" type="text" placeholder="Yorum yazın…" wire:model="yorum.{{ $g->id }}" maxlength="3000">
                        </form>
                    </div>
                @endif
            </article>
        @empty
            <div class="ek-card ek-empty">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-megaphone-line') }}Henüz gönderi yok. İlk duyuruyu siz paylaşın.</div>
        @endforelse
        @if ($dahaVar)
            <button type="button" class="ek-btn" style="align-self:center" wire:click="daha">Daha fazla göster</button>
        @endif
    </div>

    {{-- Yan sütun --}}
    <aside class="ek-col" style="gap:16px">
        <div class="ek-card" style="padding:14px 16px">
            <div class="ek-section-t">Kısayollar</div>
            <div class="ek-col" style="gap:6px">
                <a class="ek-btn" style="justify-content:flex-start" href="{{ \Paymenter\Extensions\Others\Ekip\Admin\Pages\Mesajlar::getUrl() }}" wire:navigate>{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-chat-3-line') }} Mesajlar</a>
                <a class="ek-btn" style="justify-content:flex-start" href="{{ \Paymenter\Extensions\Others\Ekip\Admin\Resources\TalepResource::getUrl('create') }}" wire:navigate>{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-question-answer-line') }} Departmana talep aç</a>
                <a class="ek-btn" style="justify-content:flex-start" href="{{ \Paymenter\Extensions\Others\Ekip\Admin\Pages\SirketYapisi::getUrl() }}" wire:navigate>{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-organization-chart') }} Şirket yapısı</a>
            </div>
        </div>
        <div class="ek-card" style="padding:14px 16px">
            <div class="ek-section-t">Departmanlarım</div>
            @forelse ($benimDepler as $d)
                <div class="ek-row" style="padding:4px 0">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-building-2-line', 'ek-muted') }}<span class="ek-small">{{ $d->tam_ad }}</span></div>
            @empty
                <div class="ek-small ek-muted">Henüz bir departmana eklenmediniz.</div>
            @endforelse
        </div>
        <div class="ek-card" style="padding:14px 16px">
            <div class="ek-section-t">Şu an çevrimiçi ({{ $cevrimici->count() }})</div>
            <div class="ek-col" style="gap:4px">
                @forelse ($cevrimici as $p)
                    <a class="ek-row" style="text-decoration:none;padding:3px 0" href="{{ \Paymenter\Extensions\Others\Ekip\Admin\Pages\Mesajlar::getUrl(['kisi' => $p->id]) }}" title="Mesaj gönder">
                        @include('ekip::av', ['u' => $p, 'cls' => 'sm', 'on' => true])<span class="ek-small ek-trunc">{{ $p->name }}</span>
                    </a>
                @empty
                    <div class="ek-small ek-muted">Şu an kimse çevrimiçi değil.</div>
                @endforelse
            </div>
        </div>
    </aside>
</div>
@include('ekip::lightbox')
</x-filament-panels::page>
