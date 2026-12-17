@php
    use Paymenter\Extensions\Others\Ekip\Ekip;
    $gun = function ($t) {
        if ($t->isToday()) return 'Bugün';
        if ($t->isYesterday()) return 'Dün';
        return $t->translatedFormat($t->isCurrentYear() ? 'd F l' : 'd F Y');
    };
    $kisa = function ($t) {
        if (!$t) return '';
        if ($t->isToday()) return $t->format('H:i');
        if ($t->isYesterday()) return 'Dün';
        if ($t->gt(now()->subDays(6))) return $t->translatedFormat('D');
        return $t->format('d.m.y');
    };
@endphp
<x-filament-panels::page>
<div class="ek ek-card ek-chat {{ $sohbet ? 'open' : '' }} {{ $sohbet && $sohbet->tur === 'grup' ? 'has-info' : '' }}" wire:poll.4s.visible="yokla">

    {{-- ===== Sohbet listesi ===== --}}
    <aside class="ek-side">
        <div class="ek-side-h">
            <div class="ek-row">
                <div class="ek-grow" style="font-size:18px;font-weight:700">Mesajlar</div>
                <button class="ek-ib" type="button" title="Yeni sohbet" x-on:click="$dispatch('open-modal', { id: 'ekip-yeni' })">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-chat-new-line') }}</button>
                <button class="ek-ib" type="button" title="Yeni grup" wire:click="grupAc">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-group-line') }}</button>
            </div>
            <div style="position:relative">
                {{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-search-line', 'ek-muted', 'position:absolute;left:10px;top:9px') }}
                <input class="ek-input" style="padding-left:32px" type="search" placeholder="Sohbet ara" wire:model.live.debounce.250ms="ara">
            </div>
        </div>
        <div class="ek-list">
            @forelse ($liste as $c)
                <button type="button" wire:key="c-{{ $c['id'] }}" wire:click="sec({{ $c['id'] }})"
                    class="ek-conv {{ $sohbet?->id === $c['id'] ? 'act' : '' }} {{ $c['okunmamis'] ? 'unread' : '' }}">
                    @if ($c['tur'] === 'grup')
                        @include('ekip::av', ['ad' => $c['ad'], 'id' => $c['id'] + 7, 'cls' => 'grp', 'ikon' => $c['departman'] ? 'ri-building-2-line' : 'ri-group-line'])
                    @else
                        @include('ekip::av', ['u' => $c['karsi'], 'on' => $c['cevrimici']])
                    @endif
                    <span class="ek-grow">
                        <span class="ek-row" style="gap:6px">
                            <span class="ad ek-trunc ek-grow">{{ $c['ad'] }}</span>
                            <span class="ek-xs ek-muted" style="flex:none">{{ $kisa($c['son']?->created_at) }}</span>
                        </span>
                        <span class="ek-row" style="gap:6px">
                            <span class="alt ek-trunc ek-grow">
                                @if ($c['son'])
                                    @if ($c['son']->silindi_at) <i>Mesaj silindi</i>
                                    @else
                                        @if ($c['son']->user_id === $uid) Siz: @elseif ($c['tur'] === 'grup' && $c['son']->user) {{ $c['son']->user->first_name }}: @endif
                                        {{ $c['son']->metin ? \Illuminate\Support\Str::limit($c['son']->metin, 60) : '📎 Dosya' }}
                                    @endif
                                @else
                                    <span class="ek-muted">{{ $c['departman'] ? 'Departman sohbeti' : 'Henüz mesaj yok' }}</span>
                                @endif
                            </span>
                            @if ($c['okunmamis'])<span class="ek-count">{{ $c['okunmamis'] > 99 ? '99+' : $c['okunmamis'] }}</span>@endif
                        </span>
                    </span>
                </button>
            @empty
                <div class="ek-empty">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-chat-smile-2-line') }}
                    {{ $ara !== '' ? 'Aramaya uyan sohbet yok.' : 'Henüz sohbetiniz yok. Sağ üstteki düğmeyle bir iş arkadaşınıza yazın ya da grup kurun.' }}
                </div>
            @endforelse
        </div>
    </aside>

    {{-- ===== Sohbet ===== --}}
    <section class="ek-main"
        x-data="{
            surukle: false,
            asagi(zorla) { const el = this.$refs.liste; if (!el) return; if (zorla || el.scrollHeight - el.scrollTop - el.clientHeight < 160) el.scrollTop = el.scrollHeight; },
            yukle(files) { if (files && files.length) $wire.uploadMultiple('yeniDosyalar', files); },
        }"
        x-init="$nextTick(() => asagi(true)); new MutationObserver(() => asagi(false)).observe($el, { childList: true, subtree: true })"
        x-on:ekip-asagi.window="$nextTick(() => { asagi(true); if ($refs.yaz) $refs.yaz.style.height = 'auto' })"
        x-on:ekip-odak.window="$nextTick(() => $refs.yaz?.focus())"
        x-on:dragover.prevent="surukle = true" x-on:dragleave.self="surukle = false"
        x-on:drop.prevent="surukle = false; yukle($event.dataTransfer.files)"
        style="position:relative">
        @if ($sohbet)
            @php $karsi = $sohbet->karsiFor($uid); @endphp
            <header class="ek-main-h">
                <button class="ek-ib ek-back" type="button" wire:click="kapat" title="Geri">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-arrow-left-line') }}</button>
                @if ($sohbet->tur === 'grup')
                    @include('ekip::av', ['ad' => $sohbet->ad, 'id' => $sohbet->id + 7, 'cls' => 'grp', 'ikon' => $sohbet->departman_id ? 'ri-building-2-line' : 'ri-group-line'])
                @else
                    @include('ekip::av', ['u' => $karsi, 'on' => Ekip::cevrimici($ayarlar[$karsi?->id] ?? null)])
                @endif
                <div class="ek-grow">
                    <div class="ek-b ek-trunc" style="font-size:15px">{{ $sohbet->adFor($uid) }}</div>
                    <div class="ek-xs ek-muted ek-trunc">
                        @if ($sohbet->tur === 'grup')
                            {{ $uyeler->count() }} üye{{ $sohbet->departman_id ? ' · departman sohbeti' : '' }}
                        @elseif ($karsi)
                            @php $ka = $ayarlar[$karsi->id] ?? null; @endphp
                            {{ Ekip::cevrimici($ka) ? 'Çevrimiçi' : ($ka?->son_gorulme ? 'Son görülme ' . $ka->son_gorulme->diffForHumans() : $karsi->role?->name) }}
                        @endif
                    </div>
                </div>
                <button class="ek-ib {{ $benimUyelik?->sessiz ? 'on' : '' }}" type="button" wire:click="sessiz"
                    title="{{ $benimUyelik?->sessiz ? 'Bildirimler kapalı (açmak için tıklayın)' : 'Bu sohbetin bildirimlerini kapat' }}">
                    {{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon($benimUyelik?->sessiz ? 'ri-notification-off-line' : 'ri-notification-3-line') }}
                </button>
                @if ($sohbet->tur === 'grup' && !$sohbet->departman_id && $yonetici)
                    <button class="ek-ib" type="button" wire:click="grupAc(true)" title="Grubu yönet">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-settings-3-line') }}</button>
                @endif
            </header>

            <div class="ek-msgs" x-ref="liste">
                @if ($dahaVar)
                    <button type="button" class="ek-btn sm" style="align-self:center;margin-bottom:8px" wire:click="daha">Daha eski mesajlar</button>
                @endif
                @php $onceki = null; $sonGun = null; @endphp
                @foreach ($mesajlar as $m)
                    @if ($sonGun !== $m->created_at->toDateString())
                        <div class="ek-day">{{ $gun($m->created_at) }}</div>
                        @php $onceki = null; $sonGun = $m->created_at->toDateString(); @endphp
                    @endif
                    @if ($m->user_id === null)
                        <div class="ek-sys" wire:key="m-{{ $m->id }}">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-information-line') }} {{ $m->metin }} · {{ $m->created_at->format('H:i') }}</div>
                        @php $onceki = null; @endphp
                        @continue
                    @endif
                    @php
                        $ben = $m->user_id === $uid;
                        $devam = $onceki && $onceki->user_id === $m->user_id && $m->created_at->diffInMinutes($onceki->created_at, true) < 5;
                        $sonraki = $mesajlar[$loop->index + 1] ?? null;
                        $sonGrup = !$sonraki || $sonraki->user_id !== $m->user_id || $sonraki->created_at->diffInMinutes($m->created_at, true) >= 5 || !$sonraki->created_at->isSameDay($m->created_at);
                        $tepkiler = \Paymenter\Extensions\Others\Ekip\Models\Tepki::ozet($m->tepkiler, $uid);
                    @endphp
                    <div id="m-{{ $m->id }}" wire:key="m-{{ $m->id }}" class="ek-m {{ $ben ? 'me' : '' }} {{ $devam ? 'cont' : 'first' }}"
                        x-data="{ hl: false }" :class="hl && 'hl'" x-on:ekip-vurgula.window="if ($event.detail == {{ $m->id }}) { hl = true; setTimeout(() => hl = false, 1600) }">
                        @if (!$ben)
                            @include('ekip::av', ['u' => $m->user, 'cls' => 'sm' . ($sonGrup ? '' : ' hide')])
                        @endif
                        <div style="min-width:0;display:flex;flex-direction:column;{{ $ben ? 'align-items:flex-end' : '' }}">
                            <div class="ek-bub {{ $m->silindi_at ? 'del' : '' }}">
                                @if (!$ben && !$devam && $sohbet->tur === 'grup')
                                    <div class="who" style="color:hsl({{ Ekip::ton($m->user_id) }} 55% 45%)">{{ $m->user?->name ?? 'Silinmiş kullanıcı' }}</div>
                                @endif
                                @if ($m->silindi_at)
                                    {{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-forbid-line') }} Bu mesaj silindi
                                @else
                                    @if ($m->yanit)
                                        @php $yr = $m->yanit->ekler->first(fn ($e) => $e->resimMi()); @endphp
                                        <div class="ek-quote" x-on:click="document.getElementById('m-{{ $m->yanit->id }}')?.scrollIntoView({ behavior: 'smooth', block: 'center' }); $dispatch('ekip-vurgula', {{ $m->yanit->id }})">
                                            @if ($yr)<img src="{{ $yr->url() }}" alt="">@endif
                                            <span class="ek-grow"><b>{{ $m->yanit->user?->name ?? 'Sistem' }}</b><br>
                                                <span class="ek-trunc" style="display:block;opacity:.85">{{ $m->yanit->silindi_at ? 'Silinmiş mesaj' : ($m->yanit->metin ? \Illuminate\Support\Str::limit($m->yanit->metin, 90) : ($yr ? '📷 Resim' : '📎 Dosya')) }}</span></span>
                                        </div>
                                    @endif
                                    @if ($m->ekler->isNotEmpty())
                                        @include('ekip::ekler', ['ekler' => $m->ekler])
                                    @endif
                                    @if ($m->metin)
                                        <div class="ek-text">{{ Ekip::metin($m->metin) }}</div>
                                    @endif
                                @endif
                                <div class="meta">{{ $m->duzenlendi_at && !$m->silindi_at ? 'düzenlendi · ' : '' }}{{ $m->created_at->format('H:i') }}</div>
                            </div>
                            @if ($tepkiler)
                                <div class="ek-reacts">
                                    @foreach ($tepkiler as $emo => $t)
                                        <button type="button" class="ek-react {{ $t['ben'] ? 'ben' : '' }}" title="{{ $t['kisiler'] }}" wire:click="tepki({{ $m->id }}, '{{ $emo }}')">{{ $emo }} <b style="font-size:11px">{{ $t['sayi'] }}</b></button>
                                    @endforeach
                                </div>
                            @endif
                        </div>
                        @unless ($m->silindi_at)
                            <div class="ek-tools">
                                @foreach ($emojiler as $emo)
                                    <button type="button" title="Tepki ver" wire:click="tepki({{ $m->id }}, '{{ $emo }}')">{{ $emo }}</button>
                                @endforeach
                                <button type="button" title="Yanıtla" wire:click="yanitla({{ $m->id }})">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-reply-line') }}</button>
                                @if ($ben)
                                    @if ($m->metin)<button type="button" title="Düzenle" wire:click="duzenle({{ $m->id }})">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-edit-line') }}</button>@endif
                                    <button type="button" title="Sil" wire:click="sil({{ $m->id }})" wire:confirm="Mesaj herkes için silinsin mi?">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-delete-bin-line') }}</button>
                                @endif
                            </div>
                        @endunless
                    </div>
                    @php $onceki = $m; @endphp
                @endforeach
                @if ($mesajlar->isEmpty())
                    <div class="ek-empty" style="margin:auto">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-chat-smile-2-line') }}İlk mesajı siz yazın.</div>
                @endif
            </div>

            <div class="ek-compose">
                @if ($yanit)
                    <div class="ek-replybar">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-reply-line', '', 'color:var(--ek-pri)') }}
                        <span class="ek-grow"><b>{{ $yanit->user?->name }}</b> adlı kişiye yanıt<br><span class="ek-muted ek-trunc" style="display:block">{{ $yanit->metin ? \Illuminate\Support\Str::limit($yanit->metin, 100) : '📎 Dosya' }}</span></span>
                        <button class="ek-ib" type="button" wire:click="vazgec" title="Vazgeç">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-close-line') }}</button>
                    </div>
                @elseif ($duzenleId)
                    <div class="ek-replybar">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-edit-line', '', 'color:var(--ek-pri)') }}<span class="ek-grow"><b>Mesajı düzenliyorsunuz</b></span>
                        <button class="ek-ib" type="button" wire:click="vazgec" title="Vazgeç">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-close-line') }}</button>
                    </div>
                @endif
                @if ($dosyalar)
                    <div class="ek-thumbs">
                        @foreach ($dosyalar as $i => $f)
                            <div class="ek-thumb" wire:key="d-{{ $i }}-{{ $f->getFilename() }}" title="{{ $f->getClientOriginalName() }}">
                                @php $onizle = null; @endphp
                                @if (str_starts_with((string) $f->getMimeType(), 'image/'))
                                    @php rescue(function () use ($f, &$onizle) { $onizle = $f->temporaryUrl(); }, null, false); @endphp
                                @endif
                                @if ($onizle)<img src="{{ $onizle }}" alt="">@else {{ strtoupper($f->getClientOriginalExtension() ?: 'DOSYA') }}<br>{{ \Illuminate\Support\Str::limit($f->getClientOriginalName(), 14) }} @endif
                                <button type="button" wire:click="dosyaKaldir({{ $i }})" title="Kaldır">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-close-line') }}</button>
                            </div>
                        @endforeach
                    </div>
                @endif
                <div wire:loading wire:target="yeniDosyalar" class="ek-small ek-muted" style="margin-bottom:6px;display:none">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-loader-4-line') }} Dosya yükleniyor…</div>
                @error('dosyalar')<div class="ek-err" style="margin:0 0 6px">{{ $message }}</div>@enderror
                @error('metin')<div class="ek-err" style="margin:0 0 6px">{{ $message }}</div>@enderror
                <form class="ek-compose-box" wire:submit="gonder">
                    <label class="ek-ib" title="Dosya veya resim ekle" style="margin:0">
                        {{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-attachment-2') }}
                        <input type="file" multiple wire:model="yeniDosyalar" style="display:none" accept="image/*,.pdf,.txt,.log,.csv,.docx,.xlsx,.odt,.ods,.mp4,.webm,.mov,.mp3,.wav,.ogg">
                    </label>
                    <textarea x-ref="yaz" rows="1" wire:model="metin" placeholder="Mesaj yazın…" title="Enter gönderir, Shift+Enter alt satır. Resim yapıştırabilir ya da sürükleyebilirsiniz."
                        x-on:input="$el.style.height = 'auto'; $el.style.height = Math.min($el.scrollHeight, 160) + 'px'"
                        x-on:keydown.enter="if (!$event.shiftKey && !$event.isComposing) { $event.preventDefault(); $wire.gonder() }"
                        x-on:keydown.escape="$wire.vazgec()"
                        x-on:paste="if ($event.clipboardData.files.length) { $event.preventDefault(); yukle($event.clipboardData.files) }"></textarea>
                    <button class="ek-send" type="submit" title="Gönder" wire:loading.attr="disabled" wire:target="gonder,yeniDosyalar">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-send-plane-2-fill') }}</button>
                </form>
            </div>
            <div class="ek-drop" x-show="surukle" style="display:none"><span>{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-upload-cloud-2-line') }} Dosyaları bırakın</span></div>
        @else
            <div class="ek-empty" style="margin:auto">
                {{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-chat-3-line') }}
                <div class="ek-b" style="font-size:16px;color:var(--ek-text);margin-bottom:4px">Bir sohbet seçin</div>
                İş arkadaşlarınızla birebir yazışabilir, grup kurabilir; dosya ve resim gönderebilirsiniz.
                <div class="ek-row" style="justify-content:center;margin-top:14px">
                    <button class="ek-btn pri" type="button" x-on:click="$dispatch('open-modal', { id: 'ekip-yeni' })">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-chat-new-line') }} Yeni sohbet</button>
                    <button class="ek-btn" type="button" wire:click="grupAc">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-group-line') }} Grup oluştur</button>
                </div>
            </div>
        @endif
    </section>

    {{-- ===== Grup bilgisi ===== --}}
    @if ($sohbet && $sohbet->tur === 'grup')
        <aside class="ek-info">
            <div style="text-align:center;margin-bottom:14px">
                @include('ekip::av', ['ad' => $sohbet->ad, 'id' => $sohbet->id + 7, 'cls' => 'lg grp', 'ikon' => $sohbet->departman_id ? 'ri-building-2-line' : 'ri-group-line'])
                <div class="ek-b" style="margin-top:8px;font-size:15px">{{ $sohbet->ad }}</div>
                @if ($sohbet->aciklama)<div class="ek-small ek-muted" style="margin-top:4px">{{ $sohbet->aciklama }}</div>@endif
            </div>
            <div class="ek-section-t">Üyeler ({{ $uyeler->count() }})</div>
            <div class="ek-col" style="gap:2px">
                @foreach ($uyeler as $u)
                    <div class="ek-row" style="padding:5px 2px" wire:key="u-{{ $u->id }}">
                        @include('ekip::av', ['u' => $u->user, 'cls' => 'sm', 'on' => Ekip::cevrimici($ayarlar[$u->user_id] ?? null)])
                        <span class="ek-grow ek-trunc ek-small">{{ $u->user?->name ?? 'Silinmiş kullanıcı' }}{{ $u->user_id === $uid ? ' (siz)' : '' }}</span>
                        @if ($u->yonetici)<span class="ek-badge pri">Yönetici</span>@endif
                        @if ($yonetici && !$sohbet->departman_id && $u->user_id !== $uid)
                            <button class="ek-ib" style="width:26px;height:26px;font-size:14px" type="button" wire:click="yoneticiDegistir({{ $u->user_id }})"
                                title="{{ $u->yonetici ? 'Yöneticilikten al' : 'Yönetici yap' }}">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon($u->yonetici ? 'ri-shield-user-fill' : 'ri-shield-user-line') }}</button>
                        @endif
                    </div>
                @endforeach
            </div>
            @if ($sohbet->departman_id)
                <p class="ek-xs ek-muted" style="margin-top:12px">Departman sohbetinin üyeleri departman üyeliğine göre otomatik belirlenir (Ekip › Departmanlar).</p>
            @else
                <div class="ek-col" style="margin-top:16px">
                    @if ($yonetici)<button class="ek-btn sm" type="button" wire:click="grupAc(true)">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-user-add-line') }} Üyeleri düzenle</button>@endif
                    <button class="ek-btn sm danger" type="button" wire:click="ayril" wire:confirm="Gruptan ayrılmak istiyor musunuz?">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-logout-box-r-line') }} Gruptan ayrıl</button>
                </div>
            @endif
        </aside>
    @endif
</div>

{{-- Yeni sohbet --}}
<x-filament::modal id="ekip-yeni" width="md" heading="Yeni sohbet">
    <div class="ek">
        <input class="ek-input" type="search" placeholder="Kişi ara" wire:model.live.debounce.250ms="kisiAra" style="margin-bottom:8px">
        <div class="ek-col" style="gap:2px;max-height:50vh;overflow-y:auto">
            @forelse ($personel as $p)
                <button type="button" class="ek-conv" wire:click="ozelBaslat({{ $p->id }})" wire:key="p-{{ $p->id }}">
                    @include('ekip::av', ['u' => $p, 'on' => Ekip::cevrimici($ayarlar[$p->id] ?? null)])
                    <span class="ek-grow"><span class="ad ek-trunc" style="display:block">{{ $p->name }}</span><span class="alt ek-trunc" style="display:block">{{ $p->role?->name }}</span></span>
                </button>
            @empty
                <div class="ek-empty">Personel bulunamadı.</div>
            @endforelse
        </div>
    </div>
</x-filament::modal>

{{-- Grup oluştur / düzenle --}}
<x-filament::modal id="ekip-grup" width="lg" :heading="$grupId ? 'Grubu düzenle' : 'Yeni sohbet grubu'">
    <form class="ek ek-col" style="gap:14px" wire:submit="grupKaydet">
        <div>
            <label class="ek-label">Grup adı</label>
            <input class="ek-input" type="text" wire:model="grup.ad" maxlength="80" placeholder="ör. Sunucu bakım ekibi">
            @error('grup.ad')<div class="ek-err">{{ $message }}</div>@enderror
        </div>
        <div>
            <label class="ek-label">Açıklama <span class="ek-muted" style="font-weight:400">(isteğe bağlı)</span></label>
            <input class="ek-input" type="text" wire:model="grup.aciklama" maxlength="300">
        </div>
        <div>
            <label class="ek-label">Üyeler ({{ count($grup['uyeler']) }} seçili)</label>
            <input class="ek-input" type="search" placeholder="Kişi ara" wire:model.live.debounce.250ms="kisiAra" style="margin-bottom:6px">
            <div style="max-height:260px;overflow-y:auto;border:1px solid var(--ek-line);border-radius:9px;padding:4px">
                @foreach ($personel as $p)
                    <label class="ek-check" wire:key="g-{{ $p->id }}">
                        <input type="checkbox" value="{{ $p->id }}" wire:model.live="grup.uyeler">
                        @include('ekip::av', ['u' => $p, 'cls' => 'sm'])
                        <span class="ek-grow ek-trunc">{{ $p->name }} <span class="ek-muted ek-small">· {{ $p->role?->name }}</span></span>
                    </label>
                @endforeach
            </div>
            @error('grup.uyeler')<div class="ek-err">En az bir üye seçin.</div>@enderror
        </div>
        <div class="ek-row" style="justify-content:space-between">
            <span>
                @if ($grupId)
                    <button type="button" class="ek-btn danger" wire:click="grupSil" wire:confirm="Grup ve tüm mesajları silinsin mi? Bu işlem geri alınamaz.">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-delete-bin-line') }} Grubu sil</button>
                @endif
            </span>
            <span class="ek-row">
                <button type="button" class="ek-btn" x-on:click="$dispatch('close-modal', { id: 'ekip-grup' })">Vazgeç</button>
                <button type="submit" class="ek-btn pri">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-check-line') }} {{ $grupId ? 'Kaydet' : 'Grubu oluştur' }}</button>
            </span>
        </div>
    </form>
</x-filament::modal>

@include('ekip::lightbox')
</x-filament-panels::page>
