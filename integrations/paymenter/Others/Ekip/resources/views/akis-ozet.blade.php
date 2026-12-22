@php use Paymenter\Extensions\Others\Ekip\Admin\Pages\Akis; use Paymenter\Extensions\Others\Ekip\Admin\Pages\Mesajlar; use Paymenter\Extensions\Others\Ekip\Admin\Resources\TalepResource; @endphp
<div class="ek ek-card" style="padding:14px 18px;margin-bottom:8px">
    <div class="ek-row ek-wrap" style="margin-bottom:{{ $gonderiler->isNotEmpty() ? '10px' : '0' }}">
        {{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-megaphone-line', '', 'font-size:20px;color:var(--ek-pri)') }}
        <span class="ek-b ek-grow" style="font-size:15px">Ekip</span>
        <a class="ek-btn sm" href="{{ Mesajlar::getUrl() }}" wire:navigate>{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-chat-3-line') }} Mesajlar @if ($mesaj)<span class="ek-count">{{ $mesaj }}</span>@endif</a>
        <a class="ek-btn sm" href="{{ TalepResource::getUrl() }}" wire:navigate>{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-question-answer-line') }} İç talepler @if ($talep)<span class="ek-count" style="background:var(--warning-600)">{{ $talep }}</span>@endif</a>
        <a class="ek-btn sm pri" href="{{ Akis::getUrl() }}" wire:navigate>Akışa git</a>
    </div>
    @foreach ($gonderiler as $g)
        <a href="{{ Akis::getUrl() }}#g-{{ $g->id }}" class="ek-row" style="text-decoration:none;padding:7px 0;border-top:1px solid var(--ek-line);align-items:flex-start">
            @include('ekip::av', ['u' => $g->user, 'cls' => 'sm'])
            <span class="ek-grow">
                <span class="ek-small"><b>{{ $g->user?->name }}</b>
                    @if ($g->onemli)<span class="ek-badge danger">Önemli</span>@endif
                    @if ($g->sabit)<span class="ek-badge warning">Sabit</span>@endif
                    <span class="ek-xs ek-muted">· {{ $g->created_at->diffForHumans() }}</span></span>
                <span class="ek-small ek-trunc" style="display:block">{{ $g->baslik ? $g->baslik . ' — ' : '' }}{{ \Illuminate\Support\Str::limit(str_replace('**', '', (string) $g->metin), 140) }}</span>
            </span>
        </a>
    @endforeach
</div>
