<?php

namespace Paymenter\Extensions\Others\SiteEditor\Models;

use Illuminate\Database\Eloquent\Model;
use Throwable;

class Page extends Model
{
    protected $table = 'ext_site_pages';

    protected $guarded = [];

    protected $casts = ['blocks' => 'array', 'is_published' => 'boolean', 'show_in_nav' => 'boolean', 'show_in_footer' => 'boolean'];

    public const KINDS = ['page' => 'Normal sayfa', 'home' => 'Ana sayfa (satış sayfası)', 'dashboard' => 'Müşteri paneli girişi'];

    /** Eklenti açık mı (kapalıysa tema varsayılan görünüme döner). */
    public static function active(): bool
    {
        return once(function () {
            try {
                return \App\Models\Extension::where('extension', 'SiteEditor')->where('enabled', true)->exists();
            } catch (Throwable) {
                return false;
            }
        });
    }

    public static function forKind(string $kind): ?self
    {
        if (!self::active()) {
            return null;
        }
        try {
            return self::where('kind', $kind)->where('is_published', true)->orderBy('sort')->first();
        } catch (Throwable) {
            return null;
        }
    }

    /** Menü / alt bilgi bağlantıları. */
    public static function links(string $where): \Illuminate\Support\Collection
    {
        if (!self::active()) {
            return collect();
        }
        try {
            return self::where('kind', 'page')->where('is_published', true)->where($where, true)->orderBy('sort')->orderBy('title')->get(['title', 'slug']);
        } catch (Throwable) {
            return collect();
        }
    }

    public function url(): string
    {
        return match ($this->kind) {
            'home' => route('home'),
            'dashboard' => route('dashboard'),
            default => route('site.page', $this->slug),
        };
    }
}
