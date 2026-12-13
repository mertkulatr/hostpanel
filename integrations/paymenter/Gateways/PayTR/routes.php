<?php

use Illuminate\Foundation\Http\Middleware\PreventRequestForgery;
use Illuminate\Support\Facades\Route;
use Paymenter\Extensions\Gateways\PayTR\PayTR;

Route::post('/extensions/gateways/paytr/callback', [PayTR::class, 'callback'])
    ->withoutMiddleware([PreventRequestForgery::class])->name('extensions.gateways.paytr.callback');
