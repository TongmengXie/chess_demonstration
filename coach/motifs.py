"""Deterministic board rules. The exchange rule produces candidates for engine confirmation."""
import chess

RULES = 'board-v1'
TAKE = 'Take mate in one'
PREVENT = 'Prevent mate in one'
LOOSE = 'Avoid a loose-piece loss'
VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5,
          chess.QUEEN: 9, chess.KING: 0}


def mate_moves(board):
    mates = []
    for move in sorted(board.legal_moves, key=chess.Move.uci):
        if board.gives_check(move):
            board.push(move)
            if board.is_checkmate():
                mates.append(move.uci())
            board.pop()
    return mates


def material_capture(board, move):
    victim = board.piece_type_at(move.to_square)
    value = 1 if board.is_en_passant(move) else VALUES.get(victim, 0)
    return value + (VALUES[move.promotion] - 1 if move.promotion else 0)


def exchange_gain(board, square):
    best = 0
    for move in board.generate_legal_captures(to_mask=chess.BB_SQUARES[square]):
        gain = material_capture(board, move)
        board.push(move)
        best = max(best, gain - exchange_gain(board, square))
        board.pop()
    return best


def detect(board):
    if board.legal_moves.count() < 2 or board.is_game_over():
        return None
    moves = sorted(board.legal_moves, key=chess.Move.uci)
    mates = mate_moves(board)
    if mates:
        return dict(motif=TAKE, acceptable=mates, refutations={}, verified=True)
    safe, unsafe = [], {}
    for move in moves:
        board.push(move)
        replies = mate_moves(board)
        board.pop()
        if replies:
            unsafe[move.uci()] = replies
        else:
            safe.append(move.uci())
    if safe and unsafe:
        return dict(motif=PREVENT, acceptable=safe, refutations=unsafe, verified=True)
    if unsafe:
        return None
    for move in moves:
        candidate_gain = material_capture(board, move)
        board.push(move)
        losses = []
        for reply in board.generate_legal_captures():
            victim = board.piece_type_at(reply.to_square)
            if VALUES.get(victim, 0) < 3:
                continue
            gain = material_capture(board, reply)
            board.push(reply)
            loss = gain - candidate_gain - exchange_gain(board, reply.to_square)
            board.pop()
            if loss >= 3:
                losses.append((loss, reply.uci()))
        board.pop()
        if losses:
            unsafe[move.uci()] = [uci for loss, uci in sorted(losses, reverse=True)
                                  if loss == max(losses)[0]]
    safe = [move.uci() for move in moves if move.uci() not in unsafe]
    if unsafe and safe:
        return dict(motif=LOOSE, acceptable=safe, refutations=unsafe, verified=False)
    return None


def geometry_key(board):
    """Group position identity across horizontal and color-reflected symmetries."""
    from hashlib import sha256

    positions = [board, board.mirror()]
    if not board.castling_rights:
        positions.extend(position.transform(chess.flip_horizontal) for position in positions[:])
    identity = min(' '.join(position.fen(en_passant='legal').split()[:4])
                   for position in positions)
    return sha256(identity.encode()).hexdigest()


def near_identity(board, reference):
    """Match one relocatable piece across otherwise identical diagrams."""
    representations = [reference, reference.mirror()]
    if not reference.castling_rights:
        representations.extend(pos.transform(chess.flip_horizontal) for pos in representations[:])
    position = board.piece_map()
    target = sorted(piece.symbol() for piece in position.values())
    for compared in representations:
        if compared.turn != board.turn or compared.castling_rights != board.castling_rights:
            continue
        if compared.has_legal_en_passant() or board.has_legal_en_passant():
            continue
        other = compared.piece_map()
        if sorted(piece.symbol() for piece in other.values()) != target:
            continue
        if sum(position.get(square) != other.get(square) for square in position.keys() | other.keys()) <= 2:
            return True
    return False
