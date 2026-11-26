import os
from datetime import datetime, timezone

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import MongoClient, ASCENDING, DESCENDING, ReturnDocument
from dotenv import load_dotenv

load_dotenv()

MONGODB_URI = os.getenv("MONGODB_URI")
# New database name so the old (non-user) data does not conflict
MONGODB_DB = os.getenv("MONGODB_DB", "documind")

if not MONGODB_URI:
    raise ValueError("MONGODB_URI not found in .env file")

client = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=5000)
db = client[MONGODB_DB]

users_collection = db["users"]
documents_collection = db["documents"]
conversations_collection = db["conversations"]


def create_indexes():
    try:
        users_collection.create_index("email", unique=True)
        documents_collection.create_index(
            [("user_id", ASCENDING), ("file_name", ASCENDING)],
            unique=True
        )
        conversations_collection.create_index(
            [("user_id", ASCENDING), ("document_id", ASCENDING), ("updated_at", DESCENDING)]
        )
    except Exception as error:
        print("Could not create indexes:", error)


create_indexes()


# ---------- helpers ----------

def now():
    return datetime.now(timezone.utc)


def to_object_id(value):
    try:
        return ObjectId(str(value))
    except (InvalidId, TypeError):
        return None


def iso(value):
    if not value:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def test_connection():
    try:
        client.admin.command("ping")
        return True
    except Exception as error:
        print("MongoDB connection failed:", error)
        return False


# ---------- users ----------

def create_user(name, email, password_hash):
    user = {
        "name": name,
        "email": email,
        "password_hash": password_hash,
        "created_at": now()
    }
    result = users_collection.insert_one(user)
    user["_id"] = result.inserted_id
    return user


def get_user_by_email(email):
    return users_collection.find_one({"email": email})


def get_user_by_id(user_id):
    object_id = to_object_id(user_id)
    if not object_id:
        return None
    return users_collection.find_one({"_id": object_id})


def public_user(user):
    return {
        "id": str(user["_id"]),
        "name": user["name"],
        "email": user["email"]
    }


# ---------- documents (always filtered by user_id) ----------

def save_document(user_id, file_name, chunks, total_pages):
    saved = documents_collection.find_one_and_update(
        {"user_id": user_id, "file_name": file_name},
        {
            "$set": {
                "chunks": chunks,
                "total_pages": total_pages,
                "total_chunks": len(chunks),
                "updated_at": now()
            },
            "$setOnInsert": {"created_at": now()}
        },
        upsert=True,
        return_document=ReturnDocument.AFTER,
        projection={"_id": 1}
    )
    return str(saved["_id"])


def serialize_document(document):
    return {
        "id": str(document["_id"]),
        "file_name": document["file_name"],
        "total_pages": document.get("total_pages"),
        "total_chunks": document.get("total_chunks"),
        "created_at": iso(document.get("created_at"))
    }


def list_documents(user_id):
    documents = documents_collection.find(
        {"user_id": user_id},
        {"chunks": 0}   # do not load heavy chunks for the list
    ).sort("created_at", -1)

    return [serialize_document(document) for document in documents]


def get_document(user_id, document_id):
    object_id = to_object_id(document_id)
    if not object_id:
        return None
    return documents_collection.find_one({"_id": object_id, "user_id": user_id})


def delete_document(user_id, document_id):
    object_id = to_object_id(document_id)
    if not object_id:
        return False

    result = documents_collection.delete_one({"_id": object_id, "user_id": user_id})

    if result.deleted_count:
        conversations_collection.delete_many({
            "user_id": user_id,
            "document_id": str(object_id)
        })
        return True

    return False


# ---------- conversations (always filtered by user_id) ----------

def serialize_conversation(conversation):
    return {
        "id": str(conversation["_id"]),
        "document_id": conversation["document_id"],
        "title": conversation.get("title", "New conversation"),
        "messages": conversation.get("messages", []),
        "created_at": iso(conversation.get("created_at")),
        "updated_at": iso(conversation.get("updated_at"))
    }


def create_conversation(user_id, document_id, title):
    timestamp = now()
    conversation = {
        "user_id": user_id,
        "document_id": document_id,
        "title": title,
        "messages": [],
        "created_at": timestamp,
        "updated_at": timestamp
    }
    result = conversations_collection.insert_one(conversation)
    conversation["_id"] = result.inserted_id
    return conversation


def get_conversation(user_id, conversation_id):
    object_id = to_object_id(conversation_id)
    if not object_id:
        return None
    return conversations_collection.find_one({"_id": object_id, "user_id": user_id})


def list_conversations(user_id, document_id):
    conversations = conversations_collection.find({
        "user_id": user_id,
        "document_id": document_id
    }).sort("updated_at", -1)

    return [serialize_conversation(conversation) for conversation in conversations]


def add_messages(user_id, conversation_id, messages):
    object_id = to_object_id(conversation_id)
    if not object_id:
        return False

    result = conversations_collection.update_one(
        {"_id": object_id, "user_id": user_id},
        {
            "$push": {"messages": {"$each": messages}},
            "$set": {"updated_at": now()}
        }
    )
    return result.matched_count > 0


def rename_conversation(user_id, conversation_id, title):
    object_id = to_object_id(conversation_id)
    if not object_id:
        return False

    result = conversations_collection.update_one(
        {"_id": object_id, "user_id": user_id},
        {"$set": {"title": title, "updated_at": now()}}
    )
    return result.matched_count > 0


def delete_conversation(user_id, conversation_id):
    object_id = to_object_id(conversation_id)
    if not object_id:
        return False

    result = conversations_collection.delete_one({"_id": object_id, "user_id": user_id})
    return result.deleted_count > 0


if __name__ == "__main__":
    print("Connected:", test_connection())