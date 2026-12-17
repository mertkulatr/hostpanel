@php use Paymenter\Extensions\Others\Ekip\Admin\Pages\Mesajlar; @endphp
<div class="ek-card ek-dep" @if ($derinlik) style="box-shadow:none;border-radius:10px" @endif>
    <div class="ek-dep-h">
        <span class="bar" style="background:var(--{{ in_array($d->renk, ['primary','success','warning','danger','info','gray']) ? $d->renk : 'primary' }}-500)"></span>
        <div class="ek-grow">
            <div class="ek-b" style="font-size:{{ $derinlik ? 14 : 15 }}px">{{ $d->ad }}</div>
            @if ($d->aciklama)<div class="ek-xs ek-muted">{{ $d->aciklama }}</div>@endif
        </div>
        <span class="ek-badge" title="Üye sayısı">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-user-line') }} {{ $d->uyeler->count() }}</span>
        @if ($d->musteri_destegi)<span class="ek-badge info" title="Müşteriler bu departmana destek talebi açabilir">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-customer-service-2-line') }}</span>@endif
    </div>
    @forelse ($uyeler as $u)
        <a class="ek-person" style="text-decoration:none" href="{{ $u->user_id === $uid ? '#' : Mesajlar::getUrl(['kisi' => $u->user_id]) }}" title="{{ $u->user_id === $uid ? '' : 'Mesaj gönder' }}">
            @include('ekip::av', ['u' => $u->user, 'on' => in_array($u->user_id, $online)])
            <span class="ek-grow">
                <span class="ek-b ek-small ek-trunc" style="display:block">{{ $u->user?->name ?? 'Silinmiş kullanıcı' }}{{ $u->user_id === $uid ? ' (siz)' : '' }}</span>
                <span class="ek-xs ek-muted ek-trunc" style="display:block">{{ $u->user?->email }}</span>
            </span>
            @if ($u->unvan)<span class="ek-badge {{ $u->unvan->renk }}">@if ($u->unvan->yonetici){{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-vip-crown-2-line') }}@endif {{ $u->unvan->ad }}</span>@endif
        </a>
    @empty
        <div class="ek-small ek-muted" style="padding:10px 16px">Üye yok.</div>
    @endforelse
    @if ($altlar->isNotEmpty())
        <div class="ek-sub ek-col" style="gap:10px">
            <div class="ek-xs ek-muted ek-b">Alt departmanlar</div>
            @foreach ($altlar as $a)
                {!! $kart($a, $derinlik + 1) !!}
            @endforeach
        </div>
    @endif
</div>
