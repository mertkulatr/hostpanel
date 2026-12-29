<div class="container mt-14">
    <div class="bg-primary-800 p-4 sm:p-6 rounded-lg mt-2">
        <h1 class="text-xl sm:text-2xl font-semibold break-words mb-3">{{ __('ticket.ticket_header', ['id' => $ticket->id, 'subject' => $ticket->subject]) }}</h1>

        <div class="md:grid grid-cols-4 flex flex-col gap-4">
            <div class="md:col-span-3">
                <div class="flex flex-col gap-4 max-h-[60vh] overflow-y-auto sm:pr-4" wire:poll.10s>
                    @foreach ($ticket->messages()->with('user')->get() as $index => $message)
                    <div class="bg-background-secondary hover:bg-background-secondary/80 border border-neutral p-4 rounded-lg w-full max-w-full sm:max-w-[85%] {{ $message->user_id === $ticket->user_id ? 'ml-auto' : 'mr-auto' }}"
                        @if ($loop->last) x-data x-init="$nextTick(() => $el.scrollIntoView({ block: 'end' }))" @endif>
                        <div class="flex items-center justify-between gap-4">
                            <div class="flex items-center gap-3">
                                <img src="{{ $message->user->avatar }}" class="size-8 rounded-full border border-neutral bg-background" alt="{{ $message->user->name }} avatar" />
                                <div class="flex flex-col">
                                    <h2 class="text-lg font-semibold">{{ $message->user->name }}</h2>
                                    <p class="text-sm text-gray-500">{{ $message->created_at->diffForHumans() }}</p>
                                </div>
                            </div>
                        </div>
                        <div class="mt-2 prose dark:prose-invert break-words max-w-full">{!! Str::markdown($message->message, [
                            'html_input' => 'escape',
                            'allow_unsafe_links' => false,
                            'renderer' => [
                            'soft_break' => "<br>"
                            ]
                            ]) !!}</div>
                        @include('yonetim::ekler', ['attachments' => $message->attachments])
                    </div>
                    @endforeach
                </div>
                <!-- Reply Form -->
                <div class="mt-4">
                    @php($kapanmaGun = (int) config('settings.cronjob_close_ticket', 3))
                    @if ($ticket->status === 'closed')
                        <div class="mb-3 rounded-lg border border-neutral bg-background-secondary p-3 text-sm">
                            Bu talep kapatıldı. Aynı konuyla ilgili yazmak isterseniz aşağıdan yanıt gönderin; talep yeniden açılır.
                        </div>
                    @elseif ($ticket->status === 'replied')
                        <div class="mb-3 rounded-lg border border-neutral bg-background-secondary p-3 text-sm">
                            Destek ekibimiz yanıt verdi. {{ $kapanmaGun }} gün içinde yanıt gelmezse talep otomatik olarak kapatılır; kapandıktan sonra yanıt yazarak yeniden açabilirsiniz.
                        </div>
                    @endif
                    <form wire:submit.prevent="save">
                        <label for="editor" class="block text-sm font-medium text-primary-100">
                            {{ __('ticket.reply') }}
                        </label>
                        <div wire:ignore>
                            <textarea id="editor"></textarea>
                        </div>
                        @error('message')
                        <p class="text-sm text-red-500 mt-1">{{ $message }}</p>
                        @enderror
                        <x-ek-yukle />
                        <div class="mt-2 flex flex-col sm:flex-row gap-2 justify-end">
                            @if (!config('settings.ticket_client_closing_disabled', false) && $ticket->status !== 'closed')
                                <x-button.danger type="button" class="sm:!w-fit order-2 sm:order-1"
                                    x-on:click.prevent="$store.confirmation.confirm({
                                        title: {{ \Illuminate\Support\Js::from(__('ticket.close_ticket')) }},
                                        message: {{ \Illuminate\Support\Js::from(__('ticket.close_ticket_confirmation')) }},
                                        confirmText: {{ \Illuminate\Support\Js::from(__('common.confirm')) }},
                                        cancelText: {{ \Illuminate\Support\Js::from(__('common.cancel')) }},
                                        callback: () => $wire.closeTicket()
                                    })">
                                    {{ __('ticket.close_ticket') }}
                                </x-button.danger>
                            @endif
                            <x-button.primary
                                type="submit"
                                class="sm:!w-fit order-1 sm:order-2"
                                wire:target="save,attachments"
                                wire:loading.attr="disabled">
                                {{ __('ticket.reply') }}
                            </x-button.primary> 
                        </div>
                    </form>
                    <x-easymde-editor />
                </div>

            </div>

            <div class="md:order-last order-first w-full col-span-3 sm:col-auto">
                <!-- Show subject and status -->
                <div class="flex flex-col w-full col-span-1">
                    <h2 class="text-2xl font-semibold bg-primary-800 p-2 px-4 rounded-md mb-2">
                        {{ __('ticket.ticket_details') }}
                    </h2>
                    <div class="font-semibold flex md:flex-col justify-between bg-primary-800 p-2 px-4 rounded-md gap-2">
                        <h4 class="h-fit">{{ __('ticket.subject') }}:</h4> {{ $ticket->subject }}
                    </div>
                    <div class="font-semibold flex md:flex-col justify-between bg-primary-800 p-2 px-4 rounded-md">
                        <h4>{{ __('ticket.status') }}:</h4> {{ __('ticket.' . $ticket->status) }}
                    </div>
                    <div class="font-semibold flex md:flex-col justify-between bg-primary-800 p-2 px-4 rounded-md">
                        <h4>{{ __('ticket.priority') }}:</h4> {{ __('ticket.' . $ticket->priority) }}
                    </div>
                    <div class="font-semibold flex md:flex-col justify-between bg-primary-800 p-2 px-4 rounded-md">
                        <h4>{{ __('ticket.created_at') }}:</h4> <span title="{{ $ticket->created_at->translatedFormat('d M Y H:i') }}">{{ $ticket->created_at->diffForHumans() }}</span>
                    </div>
                    @if ($ticket->department)
                    <div class="font-semibold flex md:flex-col justify-between bg-primary-800 p-2 px-4 rounded-md">
                        <h4>{{ __('ticket.department') }}:</h4>
                        {{ $ticket->department }}
                    </div>
                    @endif
                </div>
            </div>
        </div>
    </div>
    @include('yonetim::ek-onizleme')
</div>
