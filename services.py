from agent import Agent
from board import Board
from models import Models
from rag import Rag
from tools import BoardTools


def create_services(database):
    board = Board(database)
    models = Models()
    rag = Rag(board, database, models)
    tools = BoardTools(board, rag, models, database)
    agent = Agent(tools, database)
    return board, rag, tools, agent
