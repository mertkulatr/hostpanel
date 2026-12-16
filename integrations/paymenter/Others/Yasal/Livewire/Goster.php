<?php

namespace Paymenter\Extensions\Others\Yasal\Livewire;

use Livewire\Component;
use Paymenter\Extensions\Others\Yasal\Models\Metin;
use Paymenter\Extensions\Others\Yasal\Models\Surum;

class Goster extends Component
{
    public Metin $metin;

    /** ?surum=N: müşterinin onayladığı eski sürümü göstermek için. */
    public ?int $surum = null;

    protected $queryString = ['surum' => ['except' => null]];

    public function mount(string $slug)
    {
        $m = Metin::where('slug', $slug)->first();
        abort_if(!$m || (!$m->yayinda && !auth()->user()?->hasPermission('admin.yasal.view')), 404);
        $this->metin = $m;
    }

    public function render()
    {
        $eski = $this->surum && $this->surum !== $this->metin->surum
            ? Surum::where('metin_id', $this->metin->id)->where('surum', $this->surum)->first() : null;

        return view('yasal::goster', [
            'eski' => $eski,
            'html' => \Paymenter\Extensions\Others\Yasal\Yasal::isle($eski?->icerik ?? $this->metin->icerik),
            'digerleri' => Metin::yayinda(),
        ])->title($this->metin->baslik);
    }
}
