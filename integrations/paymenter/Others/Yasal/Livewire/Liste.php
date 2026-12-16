<?php

namespace Paymenter\Extensions\Others\Yasal\Livewire;

use Livewire\Component;
use Paymenter\Extensions\Others\Yasal\Models\Metin;

class Liste extends Component
{
    public function render()
    {
        return view('yasal::liste', ['metinler' => Metin::yayinda()])->title('Yasal bilgiler');
    }
}
