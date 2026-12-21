from collections import deque

books = {}
book_ids = set()
requests = deque()
history = []

# Add book
def add_book():
    book_id = input("Enter Book ID: ").upper()

    if book_id in book_ids:
        print("Book ID already exists!")
        return

    title = input("Enter Book Name: ")
    author = input("Enter Author: ")
    category = input("Enter Category: ")

    books[book_id] = [title, author, category, True]
    book_ids.add(book_id)

    print("Book added successfully!")


# Search book
def search_book():
    book_id = input("Enter Book ID: ").upper()

    if book_id in books:
        print("Book Found:", books[book_id])
        history.append(book_id)
    else:
        print("Book not found!")


# Previous search
def go_back():
    if history:
        history.pop()

        if history:
            print("Previous Book:", books[history[-1]][0])
        else:
            print("No previous search!")
    else:
        print("History is empty!")


# Borrow book
def borrow_book():
    book_id = input("Enter Book ID: ").upper()

    if book_id in books and books[book_id][3]:
        requests.append(book_id)
        books[book_id][3] = False
        print("Borrowing request added!")
    else:
        print("Book unavailable or not found!")


# Process request
def process_request():
    if requests:
        book_id = requests.popleft()
        print("Request processed:", books[book_id][0])
    else:
        print("No pending requests!")


# Display books using linked list
def display_books():
    for book_id, details in books.items():
        print(book_id, "->", details[0])


# Display categories
def display_categories():
    for book_id, details in books.items():
        print(details[2], ":", details[0])


# Test 10,000 books
def test_books():
    test = {}

    for i in range(1, 10001):
        test[f"BK{i:05d}"] = f"Book {i}"

    print("Total Books:", len(test))
    print("Search:", test.get("BK09999"))


# Main menu
while True:
    print("\n1.Add Book")
    print("2.Search Book")
    print("3.Go Back")
    print("4.Borrow Book")
    print("5.Process Request")
    print("6.Display Books")
    print("7.Display Categories")
    print("8.Test 10000 Books")
    print("9.Exit")

    choice = input("Enter choice: ")

    if choice == "1":
        add_book()
    elif choice == "2":
        search_book()
    elif choice == "3":
        go_back()
    elif choice == "4":
        borrow_book()
    elif choice == "5":
        process_request()
    elif choice == "6":
        display_books()
    elif choice == "7":
        display_categories()
    elif choice == "8":
        test_books()
    elif choice == "9":
        print("Thank you!")
        break
    else:
        print("Invalid choice!")