<?php

use Illuminate\Support\Facades\Route;
use Paymenter\Extensions\Gateways\HavaleEFT\HavaleEFT;

Route::middleware(['web', 'auth'])->post('/extensions/gateways/havale-eft/{invoice}/notify', [HavaleEFT::class, 'notify'])
    ->name('extensions.gateways.havaleeft.notify');
