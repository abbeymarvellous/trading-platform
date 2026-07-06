<?php

namespace App\Http\Controllers\Admin;

use App\Enums\SenderType;
use App\Http\Controllers\Controller;
use App\Http\Requests\Admin\StoreAdminTicketMessageRequest;
use App\Http\Requests\Admin\UpdateSupportTicketRequest;
use App\Http\Resources\SupportTicketResource;
use App\Jobs\SendSubscriberMail;
use App\Models\SupportTicket;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;

class SupportTicketController extends Controller
{
    public function index(Request $request): JsonResponse
    {
        $tickets = SupportTicket::query()
            ->with('subscriber')
            ->when($request->filled('status'), fn ($q) => $q->where('status', $request->string('status')->value()))
            ->latest()
            ->paginate(25);

        return SupportTicketResource::collection($tickets)->response();
    }

    public function show(SupportTicket $supportTicket): JsonResponse
    {
        return (new SupportTicketResource($supportTicket->load('messages')))->response();
    }

    public function update(UpdateSupportTicketRequest $request, SupportTicket $supportTicket): JsonResponse
    {
        $supportTicket->update($request->validated());

        return (new SupportTicketResource($supportTicket))->response();
    }

    public function storeMessage(StoreAdminTicketMessageRequest $request, SupportTicket $supportTicket): JsonResponse
    {
        $message = $request->string('message')->value();

        $supportTicket->messages()->create([
            'sender_type' => SenderType::Admin->value,
            'message' => $message,
        ]);

        SendSubscriberMail::dispatch(
            $supportTicket->subscriber_id,
            "Reply to your support ticket: {$supportTicket->subject}",
            'You have a new reply on your support ticket',
            [$message],
        );

        return (new SupportTicketResource($supportTicket->load('messages')))->response()->setStatusCode(201);
    }
}
