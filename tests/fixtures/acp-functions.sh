# Shared synthetic peer functions for the Rust subprocess tests.
handshake() {
    IFS= read -r message || exit 90
    printf '%s\n' "$message" > "$HOME/initialize"
    printf '%s\n' '{"jsonrpc":"2.0","id":0,"result":{"protocolVersion":1}}'
    IFS= read -r message || exit 90
    printf '%s\n' "$message" > "$HOME/session"
    printf '%s\n' '{"jsonrpc":"2.0","id":1,"result":{"sessionId":"fixture"}}'
    IFS= read -r message || exit 90
    printf '%s\n' "$message" > "$HOME/prompt"
}

complete() {
    printf '%s\n' \
        '{"jsonrpc":"2.0","method":"session/update","params":{"sessionId":"fixture","update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"Found one match."}}}}' \
        '{"jsonrpc":"2.0","id":2,"result":{"stopReason":"end_turn"}}'
}

permission_request() {
    printf '%s\n' '{"jsonrpc":"2.0","id":2,"method":"session/request_permission","params":{"sessionId":"fixture","toolCall":{"toolCallId":"t"},"options":[{"optionId":"allow","name":"Allow","kind":"allow_once"}]}}'
    IFS= read -r message || exit 90
    printf '%s\n' "$message" > "$HOME/permission"
    IFS= read -r message || exit 90
    printf '%s\n' "$message" > "$HOME/cancel"
    printf '%s\n' '{"jsonrpc":"2.0","id":2,"result":{"stopReason":"cancelled"}}'
}
