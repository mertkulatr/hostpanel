<?php

namespace Paymenter\Extensions\Others\Ekip\Admin\Resources\TalepResource\Pages;

use Filament\Resources\Pages\CreateRecord;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\Storage;
use Illuminate\Support\Str;
use Paymenter\Extensions\Others\Ekip\Admin\Resources\TalepResource;
use Paymenter\Extensions\Others\Ekip\Ekip;
use Paymenter\Extensions\Others\Ekip\Models\Departman;
use Paymenter\Extensions\Others\Ekip\Models\Ek;
use Paymenter\Extensions\Others\Ekip\Models\Talep;

class CreateTalep extends CreateRecord
{
    protected static string $resource = TalepResource::class;

    protected static bool $canCreateAnother = false;

    public function getTitle(): string
    {
        return 'Yeni iç talep';
    }

    protected function fillForm(): void
    {
        parent::fillForm();
        // müşteri talebi sayfasındaki "Departmana sor" düğmesinden gelindiyse
        if ($t = \App\Models\Ticket::find((int) request()->query('ticket'))) {
            $this->form->fill(['ticket_id' => $t->id, 'oncelik' => 'normal', 'konu' => 'Müşteri talebi #' . $t->id . ': ' . Str::limit($t->subject, 150)]);
        }
    }

    protected function handleRecordCreation(array $data): Model
    {
        $uid = (int) Auth::id();
        $deps = array_map('intval', array_intersect(array_keys(TalepResource::departmanSecenekleri()), array_map('intval', $data['departmanlar'] ?? [])));
        $talep = Talep::create([
            'konu' => $data['konu'], 'olusturan_id' => $uid, 'oncelik' => $data['oncelik'] ?? 'normal',
            'ticket_id' => $data['ticket_id'] ?? null, 'durum' => 'acik',
        ]);
        $talep->departmanlar()->sync($deps);
        $talep->kisiler()->sync(array_map('intval', array_keys(array_intersect_key(Ekip::personelSecenekleri([$uid]), array_flip($data['kisiler'] ?? [])))));
        $m = $talep->mesajlar()->create(['user_id' => $uid, 'tur' => 'mesaj', 'metin' => $data['mesaj']]);

        foreach ((array) ($data['ekler'] ?? []) as $yol) {
            $tam = Storage::disk('local')->path($yol);
            if (!is_file($tam)) {
                continue;
            }
            Ek::create([
                'sahip_tur' => 'talep_mesaj', 'sahip_id' => $m->id, 'user_id' => $uid, 'yol' => $yol,
                'ad' => Str::limit((string) ($data['ek_adlari'][$yol] ?? basename($yol)), 200, ''),
                'mime' => (string) (new \finfo(FILEINFO_MIME_TYPE))->file($tam), 'boyut' => (int) filesize($tam),
            ]);
        }

        $oncelik = in_array($talep->oncelik, ['yuksek', 'acil'], true) ? ' [' . Talep::ONCELIKLER[$talep->oncelik] . ']' : '';
        Ekip::bildir($talep->ilgiliIdler(), 'talep', 'Yeni iç talep' . $oncelik . ': ' . Str::limit($talep->konu, 90),
            Auth::user()->name . ' → ' . Departman::whereIn('id', $deps)->pluck('ad')->implode(', '),
            TalepResource::getUrl('view', ['record' => $talep]), 'talep:' . $talep->id);

        return $talep;
    }

    protected function getRedirectUrl(): string
    {
        return TalepResource::getUrl('view', ['record' => $this->record]);
    }

    protected function getCreatedNotificationTitle(): ?string
    {
        return 'İç talep oluşturuldu; ilgili departmanlara bildirildi.';
    }
}
